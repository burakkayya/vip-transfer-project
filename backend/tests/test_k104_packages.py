"""K-95, K-104: Standart (kapora kartla, kalanı şoföre nakit) ve Plus (tamamı kartla, esnek iptal, uzun bekleme)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from app import commission
from app.models import Booking, BookingLeg, DriverLedger, DriverReceivable, ExchangeRate, Payment, Refund
from app.models.enums import LegStatus
from app.services import driver_tools, system_settings
from tests.conftest import booking_body, future, otp_login, passenger_list, pay, random_phone, region_id
from tests.test_api_driver_admin import onboard_driver, ops  # noqa: F401 - fikstür
from tests.test_k101_operations import _clean_pool  # noqa: F401 - fikstür
from tests.test_k79_daily_completion import _close_open_daily_legs  # noqa: F401 - fikstür
from tests.test_trips import _job
from tests.trip_clock import make_due, relaxed_trip_clock  # noqa: F401 - fikstür

API = "/api/v1"


@pytest.fixture(autouse=True)
def packages_on(monkeypatch):
    monkeypatch.setitem(system_settings.DEFAULTS, "payment_packages_enabled", True)


def _b(db, code) -> Booking:
    db.expire_all()
    return db.scalar(select(Booking).where(Booking.booking_code == code))


def _packages(client, body, headers=None) -> dict:
    keys = ("pickup", "dropoff", "vehicle_type_code", "pickup_at", "return_pickup_at", "passenger_count",
            "luggage_count", "country_code", "coupon_code")
    r = client.post(f"{API}/quotes", json={k: body[k] for k in keys if k in body}, headers=headers)
    assert r.status_code == 200, r.text
    return {**{p["code"]: p for p in r.json()["packages"]}, "price": D(r.json()["price"])}


def _book(client, plan, *, customer=None, paid=True, **kw):
    customer = customer or otp_login(client, random_phone())
    body = booking_body(client, headers=customer, **kw)
    pkg = _packages(client, body, customer)[plan]
    body.update(payment_plan=plan, expected_total=pkg["total"])
    r = client.post(f"{API}/me/bookings", headers=customer, json=body)
    assert r.status_code == 201, r.text
    code = r.json()["booking_code"]
    if paid:
        pay(client, customer, code)
    return customer, code, r.json()


def _daily(client, plan, *, days=3, hours_ahead=72):
    customer = otp_login(client, random_phone())
    body = {"pickup": {"region_id": region_id(client, "kemer"), "address": "Otel Örnek, Kemer"},
            "vehicle_type_code": "minivan", "start_at": future(hours_ahead), "days": days, "package": "tam",
            "passenger_count": 2, "luggage_count": 0}
    q = client.post(f"{API}/daily-quotes", json=body)
    assert q.status_code == 200, q.text
    pkg = {p["code"]: p for p in q.json()["packages"]}[plan]
    body.update(expected_total=pkg["total"], payment_plan=plan, passenger_name="Anna Schmidt",
                passengers=passenger_list(2), accept_disclosure=True, accept_distance_sales=True, locale="de")
    r = client.post(f"{API}/me/daily-bookings", headers=customer, json=body)
    assert r.status_code == 201, r.text
    pay(client, customer, r.json()["booking_code"])
    return customer, r.json()["booking_code"]


def _legs(db, code):
    return sorted(_b(db, code).legs, key=lambda x: x.leg_order)


def _run_trip(client, db, driver, leg_id):
    make_due(db, leg_id)
    db.expire_all()
    leg = db.get(BookingLeg, leg_id)
    lat = leg.dropoff_lat if leg.dropoff_lat is not None else leg.dropoff_region.latitude
    lng = leg.dropoff_lng if leg.dropoff_lng is not None else leg.dropoff_region.longitude
    for event in ("yola_cikti", "vardi", "basladi", "bitti"):
        r = client.post(f"{API}/driver/trips/{leg_id}/events", headers=driver,
                        json={"event": event, "lat": float(lat), "lng": float(lng)})
        assert r.status_code == 200, r.text
    db.expire_all()


# --- Fiyat ------------------------------------------------------------------------------


def test_seed_commission_is_25_percent(client, db):
    _, code, _ = _book(client, "plus", paid=False)
    assert _b(db, code).commission_rate == D("0.25")


def test_quote_offers_both_packages(client):
    q = _packages(client, booking_body(client))
    p = q["price"]
    s, plus = q["standard"], q["plus"]
    assert D(s["total"]) == p and s["currency"] == "EUR"
    assert D(s["card_amount"]) == (p / 4).quantize(D("0.01")) and D(s["card_amount"]) + D(s["cash_amount"]) == p
    assert D(plus["total"]) % 5 == 0 and D(plus["total"]) >= p * D("1.1") and D(plus["total"]) - p * D("1.1") < 5
    assert plus["card_amount"] == plus["total"] and D(plus["cash_amount"]) == 0


@pytest.fixture
def try_rate(db):
    db.add(ExchangeRate(rate=D("40.0000"), source="test", valid_from=datetime(2026, 1, 2, tzinfo=timezone.utc)))
    db.commit()


def _turkish(client):
    return otp_login(client, random_phone("+90532"), country_code="DE")


def test_turkish_phone_sees_both_packages_in_try(client, db, try_rate):
    """K-105: Türkiye'de yerleşik müşteriye döviz fiyatı verilmez; kapora ve araçtaki nakit de TL'dir."""
    customer, code, out = _book(client, "standard", customer=_turkish(client))
    b = _b(db, code)
    assert b.currency.value == out["currency"] == "TRY" and b.total_amount > b.price_eur * 10
    assert b.card_amount + b.cash_amount == b.total_amount and b.total_amount % 5 == 0
    payment = db.scalar(select(Payment).where(Payment.booking_id == b.id))
    assert payment.currency.value == "TRY" and payment.amount == b.card_amount
    q = _packages(client, booking_body(client, headers=customer), customer)
    assert {q[c]["currency"] for c in ("standard", "plus")} == {"TRY"}
    assert D(q["plus"]["total"]) > D(q["standard"]["total"])
    assert client.get(f"{API}/me/profile", headers=customer).json()["currency"] == "TRY"


def test_only_the_phone_decides_the_currency(client, db, try_rate):
    """İstemcinin gönderdiği ülke, profil ülkesi ve giriş yapmamış ziyaretçi TL açmaz; Türk numarası euro açamaz."""
    foreign, turkish = otp_login(client, random_phone(), country_code="TR"), _turkish(client)
    client.patch(f"{API}/me/profile", headers=foreign, json={"country_code": "TR"})
    client.patch(f"{API}/me/profile", headers=turkish, json={"country_code": "GB"})
    for headers, country, expected in ((None, "TR", "EUR"), (foreign, "TR", "EUR"), (turkish, "GB", "TRY")):
        q = _packages(client, {**booking_body(client), "country_code": country}, headers)
        assert {q[c]["currency"] for c in ("standard", "plus")} == {expected}
    assert client.get(f"{API}/me/profile", headers=foreign).json()["currency"] == "EUR"
    body = {**booking_body(client), "country_code": "GB", "payment_plan": "standard"}
    r = client.post(f"{API}/me/bookings", headers=turkish, json=body)  # ekranda euro kalmış teklif
    assert r.status_code == 409 and r.json()["error"]["code"] == "price_changed"


def test_expired_token_on_quote_is_rejected_so_the_client_refreshes(client):
    r = client.post(f"{API}/quotes", json={}, headers={"Authorization": "Bearer bozuk"})
    assert r.status_code == 401


def test_staff_and_driver_sessions_get_euro_and_logged_out_session_is_rejected(client, ops, try_rate):  # noqa: F811
    b = booking_body(client)
    b.pop("payment_plan", None)
    body = {k: b[k] for k in ("pickup", "dropoff", "vehicle_type_code", "pickup_at", "return_pickup_at",
                              "passenger_count", "luggage_count") if k in b}
    driver, _ = onboard_driver(client, ops, online=False)
    customer = _turkish(client)
    for headers, currency in ((ops, "EUR"), (driver, "EUR"), (customer, "TRY")):
        r = client.post(f"{API}/quotes", json=body, headers=headers)
        assert r.status_code == 200 and r.json()["currency"] == currency, r.text
    assert client.post(f"{API}/auth/logout-all", headers=customer).status_code < 300
    assert client.post(f"{API}/quotes", json=body, headers=customer).status_code == 401


def test_try_standard_cancellation_refunds_half_the_deposit_in_lira(client, db, try_rate):
    customer, code, out = _book(client, "standard", customer=_turkish(client), hours_ahead=26)
    q = client.get(f"{API}/me/bookings/{code}/cancellation", headers=customer).json()
    assert q["refund_percent"] == 50 and q["currency"] == "TRY"
    assert D(q["refund_amount"]) == (D(out["card_amount"]) / 2).quantize(D("0.01"), "ROUND_DOWN")
    assert client.post(f"{API}/me/bookings/{code}/cancel", headers=customer, json={}).status_code == 200
    refund = db.scalar(select(Refund).join(Payment, Refund.payment_id == Payment.id)
                       .where(Payment.booking_id == _b(db, code).id))
    assert refund.amount == D(q["refund_amount"])


def test_try_standard_trip_leaves_no_payout_and_no_debt(client, db, ops, try_rate, relaxed_trip_clock):  # noqa: F811
    _, code, _ = _book(client, "standard", customer=_turkish(client))
    driver, _ = onboard_driver(client, ops, online=False)
    leg = _legs(db, code)[0]
    assert client.post(f"{API}/driver/jobs/{leg.id}/accept", headers=driver).status_code == 200
    _run_trip(client, db, driver, leg.id)
    b = _b(db, code)
    cash = db.scalar(select(Payment).where(Payment.booking_id == b.id, Payment.purpose == "cash"))
    assert cash.currency.value == "TRY" and cash.amount == b.cash_amount
    assert db.scalar(select(DriverLedger).where(DriverLedger.booking_leg_id == leg.id)) is None
    assert db.scalar(select(DriverReceivable).where(DriverReceivable.booking_leg_id == leg.id)) is None


def test_plan_is_required_and_must_match_total(client):
    customer = otp_login(client, random_phone())
    body = booking_body(client)
    r = client.post(f"{API}/me/bookings", headers=customer, json=body)
    assert r.status_code == 400 and r.json()["error"]["code"] == "payment_plan_required"
    r = client.post(f"{API}/me/bookings", headers=customer, json={**body, "payment_plan": "plus"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "price_changed"


def test_packages_can_be_switched_off(client, monkeypatch):
    monkeypatch.setitem(system_settings.DEFAULTS, "payment_packages_enabled", False)
    customer = otp_login(client, random_phone())
    body = booking_body(client)
    q = _packages(client, body)
    assert set(q) == {"full", "price"}
    r = client.post(f"{API}/me/bookings", headers=customer, json={**body, "payment_plan": "standard"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "package_unavailable"
    r = client.post(f"{API}/me/bookings", headers=customer, json=body)
    assert r.status_code == 201 and r.json()["payment_plan"] == "full"


# --- Ödeme ve iptal -----------------------------------------------------------------------


def test_standard_charges_only_the_deposit(client, db):
    customer, code, out = _book(client, "standard", hours_ahead=72)
    b = _b(db, code)
    payment = db.scalar(select(Payment).where(Payment.booking_id == b.id))
    assert payment.amount == b.card_amount == D(out["card_amount"]) and b.status.value == "onaylandi"
    assert b.card_amount + b.cash_amount == b.total_amount == b.quoted_price
    q = client.get(f"{API}/me/bookings/{code}/cancellation", headers=customer).json()
    assert q["refund_percent"] == 100 and D(q["refund_amount"]) == b.card_amount
    assert client.post(f"{API}/me/bookings/{code}/cancel", headers=customer, json={}).status_code == 200
    refund = db.scalar(select(Refund).where(Refund.payment_id == payment.id))
    assert refund.amount == payment.amount


def test_plus_is_fully_refunded_until_24_hours_and_standard_is_not(client):
    for plan, percent in (("plus", 100), ("standard", 50)):
        customer, code, out = _book(client, plan, hours_ahead=26)
        q = client.get(f"{API}/me/bookings/{code}/cancellation", headers=customer).json()
        assert q["refund_percent"] == percent
        assert D(q["refund_amount"]) == (D(out["card_amount"]) * percent / 100).quantize(D("0.01"), "ROUND_DOWN")
    customer, code, _ = _book(client, "plus", hours_ahead=20)
    assert client.get(f"{API}/me/bookings/{code}/cancellation", headers=customer).json()["refund_percent"] == 0


def test_standard_round_trip_splits_cash_per_leg_and_leg_cancel_takes_discount_from_deposit(client, db):
    customer, code, _ = _book(client, "standard", hours_ahead=72, round_trip=True)
    out_leg, back = _legs(db, code)
    for leg in (out_leg, back):
        assert leg.cash_amount == commission.leg_split(leg).net and leg.card_amount + leg.cash_amount == leg.leg_price
    card, cash, back_card, price = out_leg.card_amount, out_leg.cash_amount, back.card_amount, out_leg.leg_price
    q = client.get(f"{API}/me/bookings/{code}/legs/{back.id}/cancellation", headers=customer).json()
    removed = D(q["discount_removed"])
    assert removed > 0 and D(q["refund_amount"]) == back_card - removed
    r = client.post(f"{API}/me/bookings/{code}/legs/{back.id}/cancel", headers=customer, json={})
    assert r.status_code == 200, r.text
    kept = _legs(db, code)[0]
    # Şoföre ödenecek nakit değişmez; geri alınan indirim kapora tarafında kalır.
    assert kept.cash_amount == cash and kept.leg_price == price and kept.card_amount == card + removed
    assert D(r.json()["cash_amount"]) == cash


# --- Yolculuk sonu -----------------------------------------------------------------------------


def test_standard_driver_collects_cash_and_gets_no_payout(client, db, ops, relaxed_trip_clock):  # noqa: F811
    _, code, _ = _book(client, "standard")
    driver, driver_id = onboard_driver(client, ops, online=False)
    job = _job(client, driver, code)
    leg = _legs(db, code)[0]
    assert job["cash_to_collect"] == f"{leg.cash_amount:.2f}" == job["driver_amount"]
    assert client.post(f"{API}/driver/jobs/{leg.id}/accept", headers=driver).status_code == 200
    _run_trip(client, db, driver, leg.id)
    b = _b(db, code)
    assert db.scalar(select(DriverLedger).where(DriverLedger.booking_leg_id == leg.id)) is None
    assert db.scalar(select(DriverReceivable).where(DriverReceivable.booking_leg_id == leg.id)) is None
    cash = db.scalar(select(Payment).where(Payment.booking_id == b.id, Payment.purpose == "cash"))
    assert cash.amount == leg.cash_amount and cash.manual_method.value == "surucu_nakit"
    # Elle iade yalnızca kart ödemesinden yapılır.
    detail = client.get(f"{API}/admin/bookings/{b.id}", headers=ops).json()
    assert detail["refund_target"]["refundable"] == f"{b.card_amount:.2f}"


def test_plus_driver_share_comes_from_normal_price(client, db, ops, relaxed_trip_clock):  # noqa: F811
    _, code, out = _book(client, "plus")
    driver, _ = onboard_driver(client, ops, online=False)
    leg = _legs(db, code)[0]
    assert D(out["plan_fee"]) == D(out["total_amount"]) - leg.leg_price > 0
    assert client.post(f"{API}/driver/jobs/{leg.id}/accept", headers=driver).status_code == 200
    _run_trip(client, db, driver, leg.id)
    entry = db.scalar(select(DriverLedger).where(DriverLedger.booking_leg_id == leg.id))
    assert entry.net_amount == (leg.leg_price * D("0.75")).quantize(D("0.01"))


def test_plus_waits_longer(client, db):
    for plan, airport, other in (("plus", 90, 30), ("standard", 60, 15)):
        _, code, _ = _book(client, plan, round_trip=True, paid=False)
        out_leg, back = _legs(db, code)
        for leg, minutes in ((out_leg, airport), (back, other)):
            leg.arrived_at = leg.pickup_at
            assert driver_tools.no_show_after(leg) == leg.pickup_at + timedelta(minutes=minutes)
        db.rollback()


def test_standard_no_show_goes_to_staff_and_is_capped_by_deposit(client, db, ops):  # noqa: F811
    _, code, _ = _book(client, "standard")
    driver, _ = onboard_driver(client, ops, online=False)
    leg = _legs(db, code)[0]
    assert client.post(f"{API}/driver/jobs/{leg.id}/accept", headers=driver).status_code == 200
    from app.services import dispatch

    leg = _legs(db, code)[0]
    now = datetime.now(timezone.utc)
    leg.status, leg.no_show_at, leg.arrived_at = LegStatus.COMPLETED, now, now
    dispatch._on_leg_finished(db, leg, now, no_show=True)
    db.commit()
    assert db.scalar(select(DriverLedger).where(DriverLedger.booking_leg_id == leg.id)) is None
    row = next(x for x in client.get(f"{API}/admin/cash-no-shows", headers=ops).json() if x["booking_code"] == code)
    assert row["driver_share"] == f"{leg.card_amount:.2f}"
    url = f"{API}/admin/cash-no-shows/{leg.id}"
    body = {"decision": "pay", "reason": "şoför kanıtlı bekledi"}
    assert client.post(url, headers=ops, json={**body, "amount": str(leg.card_amount + 1)}).status_code == 400
    assert client.post(url, headers=ops, json={**body, "amount": str(leg.card_amount)}).status_code == 200


# --- Günlük kiralama ------------------------------------------------------------------------------


def test_daily_standard_cash_is_paid_on_first_day_to_one_driver(client, db, ops, relaxed_trip_clock):  # noqa: F811
    customer, code = _daily(client, "standard")
    d1, d2, d3 = _legs(db, code)
    total_cash = _b(db, code).cash_amount
    assert total_cash == d1.cash_amount + d2.cash_amount + d3.cash_amount
    driver, _ = onboard_driver(client, ops, online=False)
    job = _job(client, driver, code)
    assert job["all_days_only"] is True
    r = client.post(f"{API}/driver/jobs/{d1.id}/accept", headers=driver)
    assert r.status_code == 409 and r.json()["error"]["code"] == "all_days_required"
    r = client.post(f"{API}/driver/jobs/{d1.id}/accept-all", headers=driver)
    assert r.status_code == 200, r.text
    trips = {t["leg_id"]: t for t in client.get(f"{API}/driver/trips", headers=driver).json()}
    assert trips[str(d1.id)]["cash_to_collect"] == f"{total_cash:.2f}" and trips[str(d2.id)]["cash_to_collect"] is None

    _run_trip(client, db, driver, d1.id)
    cash = db.scalar(select(Payment).where(Payment.booking_id == d1.booking_id, Payment.purpose == "cash"))
    assert cash.amount == total_cash
    r = client.post(f"{API}/me/bookings/{code}/days/{d3.id}/cancel", headers=customer, json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "day_cash_collected"
    r = client.post(f"{API}/admin/bookings/{d1.booking_id}/days/{d3.id}/cancel", headers=ops,
                    json={"reason": "müşteri aradı"})
    assert r.status_code == 200, r.text


def test_daily_standard_replacement_driver_is_paid_and_first_driver_owes(client, db, ops, relaxed_trip_clock):  # noqa: F811
    _, code = _daily(client, "standard", days=2)
    d1, d2 = _legs(db, code)
    first, first_id = onboard_driver(client, ops, online=False)
    second, second_id = onboard_driver(client, ops, online=False)
    # Personel tek günü ayırıp iki şoföre bölemez.
    r = client.post(f"{API}/admin/dispatch/legs/{d1.id}/assign", headers=ops, json={"driver_id": first_id})
    assert r.status_code == 409 and r.json()["error"]["code"] == "all_days_required"
    assert client.post(f"{API}/driver/jobs/{d1.id}/accept-all", headers=first).status_code == 200
    _run_trip(client, db, first, d1.id)
    # İlk gün bittikten sonra şoför hastalanırsa kalan gün başkasına verilebilir; payı platformdan gider.
    r = client.post(f"{API}/admin/dispatch/legs/{d2.id}/assign", headers=ops, json={"driver_id": second_id})
    assert r.status_code == 204, r.text
    _run_trip(client, db, second, d2.id)
    entry = db.scalar(select(DriverLedger).where(DriverLedger.booking_leg_id == d2.id))
    owed = db.scalar(select(DriverReceivable).where(DriverReceivable.booking_leg_id == d2.id))
    assert entry.driver_id == uuid.UUID(second_id) and entry.net_amount == d2.cash_amount
    assert owed.driver_id == uuid.UUID(first_id) and owed.amount == d2.cash_amount


def test_old_bookings_without_plan_keep_working(client, db):
    """Personel girişi ve paketten önceki kayıtlar: kart tutarı boş, taban bacak fiyatıdır."""
    leg = BookingLeg(leg_price=D("100"))
    from app import packages

    assert packages.leg_card(leg) == D("100")


# --- İnceleme düzeltmeleri: şoföre verilmiş nakit ve tamamlanan yolculuk -----------------------------------


def test_company_cancel_does_not_refund_the_completed_trip(client, db, ops, relaxed_trip_clock):  # noqa: F811
    _, code, _ = _book(client, "plus", hours_ahead=72, round_trip=True)
    out_leg, back = _legs(db, code)
    driver, _ = onboard_driver(client, ops, online=False)
    assert client.post(f"{API}/driver/jobs/{out_leg.id}/accept", headers=driver).status_code == 200
    _run_trip(client, db, driver, out_leg.id)
    bid, back_card = back.booking_id, _legs(db, code)[1].card_amount
    r = client.post(f"{API}/admin/bookings/{bid}/cancel", headers=ops,
                    json={"reason": "dönüşe araç bulunamadı", "source": "company"})
    assert r.status_code == 200, r.text
    refund = db.scalar(select(Refund).join(Refund.payment).where(Payment.booking_id == bid))
    assert refund.amount == back_card, "tamamlanan gidiş iade edilmez"


def _daily_with_cash_given(client, db, ops, days=3):
    """İlk günü biten, bütün günlerin nakdi şoföre verilmiş günlük Standart."""
    customer, code = _daily(client, "standard", days=days)
    driver, driver_id = onboard_driver(client, ops, online=False)
    first = _legs(db, code)[0]
    assert client.post(f"{API}/driver/jobs/{first.id}/accept-all", headers=driver).status_code == 200
    _run_trip(client, db, driver, first.id)
    return customer, code, driver, uuid.UUID(driver_id)


def test_customer_cannot_cancel_whole_daily_after_cash_was_given(client, db, ops, relaxed_trip_clock):  # noqa: F811
    customer, code, _, _ = _daily_with_cash_given(client, db, ops)
    r = client.post(f"{API}/me/bookings/{code}/cancel", headers=customer, json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "day_cash_collected"
    assert _b(db, code).status.value != "iptal"


def test_staff_cancelling_a_prepaid_day_makes_driver_owe_that_cash(client, db, ops, relaxed_trip_clock):  # noqa: F811
    _, code, _, driver_id = _daily_with_cash_given(client, db, ops)
    _, d2, d3 = _legs(db, code)
    bid, cash2, cash3 = d2.booking_id, d2.cash_amount, d3.cash_amount
    detail = client.get(f"{API}/admin/bookings/{bid}", headers=ops).json()
    assert detail["cash_to_return"] == []
    r = client.post(f"{API}/admin/bookings/{bid}/days/{d3.id}/cancel", headers=ops,
                    json={"reason": "araç arızası", "source": "company"})
    assert r.status_code == 200, r.text
    owed = db.scalar(select(DriverReceivable).where(DriverReceivable.booking_leg_id == d3.id))
    assert owed.driver_id == driver_id and owed.amount == owed.collected_amount == cash3
    rows = client.get(f"{API}/admin/bookings/{bid}", headers=ops).json()["cash_to_return"]
    assert [(x["leg_id"], x["amount"], x["status"]) for x in rows] == [(str(d3.id), f"{cash3:.2f}", "acik")]
    # Kalan gün de tam iptalle kapanınca onun nakdi eklenir; biten gün için borç yazılmaz.
    r = client.post(f"{API}/admin/bookings/{bid}/cancel", headers=ops,
                    json={"reason": "araç arızası sürüyor", "source": "company"})
    assert r.status_code == 200, r.text
    rows = db.scalars(select(DriverReceivable).join(BookingLeg, BookingLeg.id == DriverReceivable.booking_leg_id)
                      .where(BookingLeg.booking_id == bid)).all()
    assert sorted(x.amount for x in rows) == sorted([cash2, cash3])


def test_day_cancelled_while_first_day_is_running_keeps_the_collected_total(client, db, ops, relaxed_trip_clock):  # noqa: F811
    _, code = _daily(client, "standard")
    d1, _, d3 = _legs(db, code)
    total = _b(db, code).cash_amount
    driver, _ = onboard_driver(client, ops, online=False)
    client.post(f"{API}/driver/jobs/{d1.id}/accept-all", headers=driver)
    make_due(db, d1.id)
    point = {"lat": float(d1.dropoff_region.latitude), "lng": float(d1.dropoff_region.longitude)}
    for event in ("yola_cikti", "vardi", "basladi"):
        assert client.post(f"{API}/driver/trips/{d1.id}/events", headers=driver,
                           json={"event": event, **point}).status_code == 200
    r = client.post(f"{API}/admin/bookings/{d1.booking_id}/days/{d3.id}/cancel", headers=ops,
                    json={"reason": "müşteri aradı", "source": "customer"})
    assert r.status_code == 200, r.text
    assert client.post(f"{API}/driver/trips/{d1.id}/events", headers=driver,
                       json={"event": "bitti", **point}).status_code == 200
    db.expire_all()
    cash = db.scalar(select(Payment).where(Payment.booking_id == d1.booking_id, Payment.purpose == "cash"))
    assert cash.amount == total, "kayıt, şoförün gerçekten aldığı nakittir"


def test_no_show_on_a_prepaid_day_needs_no_decision(client, db, ops, relaxed_trip_clock):  # noqa: F811
    from app.services import dispatch

    _, code, _, _ = _daily_with_cash_given(client, db, ops)
    d2 = _legs(db, code)[1]
    now = datetime.now(timezone.utc)
    d2.status, d2.no_show_at, d2.arrived_at = LegStatus.COMPLETED, now, now
    dispatch._on_leg_finished(db, d2, now, no_show=True)
    db.commit()
    waiting = client.get(f"{API}/admin/cash-no-shows", headers=ops).json()
    assert code not in [x["booking_code"] for x in waiting], "şoför o günün nakdini zaten aldı"
    r = client.post(f"{API}/admin/cash-no-shows/{d2.id}", headers=ops,
                    json={"decision": "pay", "reason": "şoför kanıtlı bekledi", "amount": "1.00"})
    assert r.status_code == 409
    assert db.scalar(select(DriverLedger).where(DriverLedger.booking_leg_id == d2.id)) is None


def test_cancelling_a_standard_receivable_leaves_payment_and_invoice(client, db, ops, relaxed_trip_clock):  # noqa: F811
    from app.models import Invoice
    from tests.conftest import staff_headers

    _, code, _, _ = _daily_with_cash_given(client, db, ops)
    d3 = _legs(db, code)[2]
    bid = d3.booking_id
    client.post(f"{API}/admin/bookings/{bid}/days/{d3.id}/cancel", headers=ops,
                json={"reason": "araç arızası", "source": "company"})
    owed = db.scalar(select(DriverReceivable).where(DriverReceivable.booking_leg_id == d3.id))
    before = [i.status for i in db.scalars(select(Invoice).where(Invoice.booking_id == bid))]
    finance = staff_headers(client, db, ["muhasebe"])
    r = client.post(f"{API}/admin/receivables/{owed.id}/cancel", headers=finance,
                    json={"reason": "şoför nakdi müşteriye elden verdi"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(DriverReceivable, owed.id).status.value != "acik"
    assert db.scalar(select(Payment).where(Payment.booking_id == bid, Payment.purpose == "cash")).status.value == "odendi"
    assert [i.status for i in db.scalars(select(Invoice).where(Invoice.booking_id == bid))] == before
