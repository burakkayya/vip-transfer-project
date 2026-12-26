"""K-99: boş dönüş. Şoför önceden onay verirse dönüş yoluna uyan iş yarım hakedişle ona otomatik atanır."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models import Booking, BookingLeg, DispatchOffer, DriverLedger
from app.models.enums import LegStatus, OfferStatus
from app.services import jobs, system_settings
from tests.conftest import booking_body, otp_login, passenger_list, pay, random_phone, region_id
from tests.test_api_driver_admin import onboard_driver, ops  # noqa: F401 - fikstür
from tests.test_meeting import _codes, _event
from tests.trip_clock import relaxed_trip_clock  # noqa: F401 - fikstür

API = "/api/v1"
# Test veritabanı oturum boyunca birikir; her testin işleri ayrı güne konur ki şoförler birbirine karışmasın.
_day = iter(range(4, 60))


@pytest.fixture
def set_setting(monkeypatch):
    return lambda key, value: monkeypatch.setitem(system_settings.DEFAULTS, key, value)


def _source(client, ops, hours):
    """AYT -> kemer işini alan şoför."""
    driver, driver_id = onboard_driver(client, ops, online=False)
    customer = otp_login(client, random_phone())
    code = client.post(f"{API}/me/bookings", headers=customer, json=booking_body(client, hours_ahead=hours)).json()["booking_code"]
    pay(client, customer, code)
    job = next(j for j in client.get(f"{API}/driver/jobs", headers=driver).json() if j["booking_code"] == code)
    assert client.post(f"{API}/driver/jobs/{job['leg_id']}/accept", headers=driver).status_code == 200
    return driver, driver_id, customer, code, job["leg_id"]


def _book(client, db, source_leg_id, *, gap=60, pickup="kemer", dropoff="muratpasa", paid=True, **extra):
    """Kaynak işin tahmini varışından `gap` dakika sonra başlayan yeni rezervasyon."""
    db.expire_all()
    src = db.get(BookingLeg, source_leg_id)
    at = src.pickup_at + timedelta(minutes=(src.duration_minutes or 60) + gap)
    body = {"pickup": {"region_id": region_id(client, pickup), "address": "Otel A"},
            "dropoff": {"region_id": region_id(client, dropoff), "address": "Otel B"},
            "vehicle_type_code": "minivan", "pickup_at": at.isoformat(), "passenger_count": 2, "luggage_count": 1}
    quote = client.post(f"{API}/quotes", json=body)
    assert quote.status_code == 200, quote.text
    body.update(booking_type="planli", expected_total=quote.json()["total"], passenger_name="Bob Lee", accept_disclosure=True,
                accept_distance_sales=True, locale="en", passengers=passenger_list(2), **extra)
    customer = otp_login(client, random_phone())
    r = client.post(f"{API}/me/bookings", headers=customer, json=body)
    assert r.status_code == 201, r.text
    code = r.json()["booking_code"]
    if paid:
        pay(client, customer, code)
    return customer, code


def _leg(db, code) -> BookingLeg:
    db.expire_all()
    return db.scalar(select(BookingLeg).join(Booking).where(Booking.booking_code == code))


def _opt_in(client, driver, leg_id, home="muratpasa"):
    return client.post(f"{API}/driver/trips/{leg_id}/empty-leg", headers=driver,
                       json={"home_region_id": region_id(client, home)})


def _hours():
    return next(_day) * 24


def test_opted_in_driver_gets_the_return_job_at_half_pay(client, db, ops):
    driver, driver_id, _c, _code, leg_id = _source(client, ops, _hours())
    assert "empty_leg_ask" in _codes(client, driver, "driver")
    state = client.get(f"{API}/driver/trips/{leg_id}/empty-leg", headers=driver).json()
    assert state["available"] is True and state["opted_in"] is False and state["share_percent"] == 50
    r = _opt_in(client, driver, leg_id)
    assert r.status_code == 200 and r.json()["opted_in"] is True and r.json()["home_region"] == "Muratpaşa"

    _customer, code = _book(client, db, leg_id)
    leg = _leg(db, code)
    assert str(leg.driver_id) == driver_id and leg.status is LegStatus.ASSIGNED
    assert str(leg.empty_leg_source_leg_id) == leg_id
    trip = client.get(f"{API}/driver/trips/{leg.id}", headers=driver).json()
    full = leg.booking.total_amount * Decimal("0.75")
    assert trip["empty_leg"] is True and Decimal(trip["driver_amount"]) == (full / 2).quantize(Decimal("0.01"))
    assert "empty_leg_assigned" in _codes(client, driver, "driver")
    # Müşteri normal fiyatı öder ve olağan "sürücünüz atandı" bildirimini alır.
    assert leg.booking.discount_amount == 0
    state = client.get(f"{API}/driver/trips/{leg_id}/empty-leg", headers=driver).json()
    assert state["matched_leg_id"] == str(leg.id)


def test_half_pay_is_written_to_the_ledger(client, db, ops, relaxed_trip_clock):
    driver, _id, _c, _code, leg_id = _source(client, ops, _hours())
    _opt_in(client, driver, leg_id)
    _customer, code = _book(client, db, leg_id)
    leg = _leg(db, code)
    goal = next(x for x in client.get(f"{API}/regions").json() if x["code"] == "muratpasa")
    for event in ("yola_cikti", "vardi", "basladi"):
        _event(client, driver, leg.id, event)
    _event(client, driver, leg.id, "bitti", (float(goal["latitude"]), float(goal["longitude"])))
    row = db.scalar(select(DriverLedger).where(DriverLedger.booking_leg_id == leg.id, DriverLedger.kind == "trip"))
    total = _leg(db, code).booking.total_amount
    assert row.net_amount == (total * Decimal("0.75") / 2).quantize(Decimal("0.01"))
    assert row.gross_amount == total and row.commission_amount == total - row.net_amount


@pytest.mark.parametrize("change", [
    {"gap": 20},  # çok erken
    {"gap": 150},  # çok geç
    {"pickup": "konyaalti", "dropoff": "muratpasa"},  # alış bırakış noktasından uzak
    {"dropoff": "alanya"},  # eve doğru değil
    {"paid": False},  # ödenmedi
])
def test_job_that_does_not_fit_stays_in_the_pool(client, db, ops, change):
    driver, _id, _c, _code, leg_id = _source(client, ops, _hours())
    _opt_in(client, driver, leg_id)
    _customer, code = _book(client, db, leg_id, **change)
    jobs.match_empty_legs(db, datetime.now(timezone.utc))
    db.commit()
    leg = _leg(db, code)
    assert leg.driver_id is None and leg.empty_leg_source_leg_id is None


def test_without_consent_job_stays_in_the_pool(client, db, ops):
    driver, *_rest, leg_id = _source(client, ops, _hours())
    _customer, code = _book(client, db, leg_id)
    assert _leg(db, code).driver_id is None
    # Onay sonradan gelirse bekleyen iş o anda atanır.
    r = _opt_in(client, driver, leg_id)
    assert r.json()["matched_leg_id"] == str(_leg(db, code).id)


def test_standard_package_is_never_matched(client, db, ops, set_setting):
    set_setting("payment_packages_enabled", True)
    driver, *_rest, leg_id = _source_paid_plus(client, db, ops)
    _opt_in(client, driver, leg_id)
    _customer, code = _book_plan(client, db, leg_id, "standard")
    assert _leg(db, code).driver_id is None
    _customer, code = _book_plan(client, db, leg_id, "plus")
    assert _leg(db, code).driver_id is not None


def test_only_one_job_per_trip_and_declined_job_is_not_forced(client, db, ops):
    driver, driver_id, _c, _code, leg_id = _source(client, ops, _hours())
    _opt_in(client, driver, leg_id)
    _customer, first = _book(client, db, leg_id)
    _customer, second = _book(client, db, leg_id, gap=70)
    assert _leg(db, first).driver_id is not None and _leg(db, second).driver_id is None
    # Şoför işi bırakırsa tam hakedişle havuza döner ve ona bir daha atanmaz; sıradaki uygun iş verilir.
    leg = _leg(db, first)
    r = client.post(f"{API}/driver/trips/{leg.id}/release", headers=driver, json={"reason": "schedule"})
    assert r.status_code == 200, r.text
    leg = _leg(db, first)
    assert leg.driver_id is None and leg.empty_leg_source_leg_id is None and leg.empty_leg_rate is None
    offer = db.scalar(select(DispatchOffer).where(DispatchOffer.booking_leg_id == leg.id,
                                                  DispatchOffer.driver_id == driver_id))
    assert offer.status is OfferStatus.REJECTED
    jobs.match_empty_legs(db, datetime.now(timezone.utc))
    db.commit()
    assert _leg(db, first).driver_id is None and str(_leg(db, second).driver_id) == driver_id


def test_cancelled_source_turns_the_return_job_into_full_pay(client, db, ops):
    driver, driver_id, customer, source_code, leg_id = _source(client, ops, _hours())
    _opt_in(client, driver, leg_id)
    _customer, code = _book(client, db, leg_id)
    r = client.post(f"{API}/me/bookings/{source_code}/cancel", headers=customer, json={"reason": "plan"})
    assert r.status_code == 200, r.text
    leg = _leg(db, code)
    assert str(leg.driver_id) == driver_id and leg.empty_leg_rate is None
    trip = client.get(f"{API}/driver/trips/{leg.id}", headers=driver).json()
    assert Decimal(trip["driver_amount"]) == (leg.booking.total_amount * Decimal("0.75")).quantize(Decimal("0.01"))
    assert "empty_leg_full_pay" in _codes(client, driver, "driver")


def test_consent_can_be_withdrawn_and_belongs_to_the_driver(client, db, ops):
    driver, _id, _c, _code, leg_id = _source(client, ops, _hours())
    other, _ = onboard_driver(client, ops, online=False)
    assert _opt_in(client, other, leg_id).status_code == 404
    assert _opt_in(client, driver, leg_id).status_code == 200
    r = client.delete(f"{API}/driver/trips/{leg_id}/empty-leg", headers=driver)
    assert r.status_code == 200 and r.json()["opted_in"] is False
    _customer, code = _book(client, db, leg_id)
    assert _leg(db, code).driver_id is None
    # Yaşadığı ilçe onayla alınır, onay geri çekilince silinir.
    assert r.json()["home_region"] != "Muratpaşa"
    db.expire_all()
    from app.models import Driver, EmptyLegOptin

    assert db.get(Driver, uuid.UUID(_id)).home_region_id is None
    assert db.scalar(select(EmptyLegOptin).where(EmptyLegOptin.driver_id == uuid.UUID(_id))) is None


def test_old_consents_are_erased_after_30_days(client, db, ops):
    from app.models import EmptyLegOptin

    driver, driver_id, _c, _code, leg_id = _source(client, ops, _hours())
    assert _opt_in(client, driver, leg_id).status_code == 200
    mine = select(EmptyLegOptin).where(EmptyLegOptin.driver_id == uuid.UUID(driver_id))
    pickup = db.get(BookingLeg, uuid.UUID(str(leg_id))).pickup_at
    jobs.purge_trip_messages(db, pickup + timedelta(days=29))
    assert db.scalar(mine) is not None
    jobs.purge_trip_messages(db, pickup + timedelta(days=31))
    assert db.scalar(mine) is None
    db.rollback()


def test_not_offered_for_a_short_local_trip_or_when_disabled(client, db, ops, set_setting):
    driver, _id, _c, _code, leg_id = _source(client, ops, _hours())
    set_setting("empty_leg_enabled", False)
    assert client.get(f"{API}/driver/trips/{leg_id}/empty-leg", headers=driver).json()["available"] is False
    assert _opt_in(client, driver, leg_id).json()["error"]["code"] == "empty_leg_unavailable"
    set_setting("empty_leg_enabled", True)
    # Varış, dönülecek yere 30 km'den yakınsa boş dönüş yoktur.
    assert _opt_in(client, driver, leg_id, home="kemer").json()["error"]["code"] == "empty_leg_unavailable"


def _source_paid_plus(client, db, ops):
    driver, driver_id = onboard_driver(client, ops, online=False)
    customer = otp_login(client, random_phone())
    body = booking_body(client, hours_ahead=_hours())
    quote = client.post(f"{API}/quotes", json={k: body[k] for k in (
        "pickup", "dropoff", "vehicle_type_code", "pickup_at", "passenger_count", "luggage_count")}).json()
    plus = next(p for p in quote["packages"] if p["code"] == "plus")
    body.update(payment_plan="plus", expected_total=plus["total"])
    r = client.post(f"{API}/me/bookings", headers=customer, json=body)
    assert r.status_code == 201, r.text
    code = r.json()["booking_code"]
    pay(client, customer, code)
    job = next(j for j in client.get(f"{API}/driver/jobs", headers=driver).json() if j["booking_code"] == code)
    assert client.post(f"{API}/driver/jobs/{job['leg_id']}/accept", headers=driver).status_code == 200
    return driver, driver_id, customer, code, job["leg_id"]


def _book_plan(client, db, source_leg_id, plan):
    db.expire_all()
    src = db.get(BookingLeg, source_leg_id)
    at = src.pickup_at + timedelta(minutes=(src.duration_minutes or 60) + 60)
    body = {"pickup": {"region_id": region_id(client, "kemer"), "address": "Otel A"},
            "dropoff": {"region_id": region_id(client, "muratpasa"), "address": "Otel B"},
            "vehicle_type_code": "minivan", "pickup_at": at.isoformat(), "passenger_count": 2, "luggage_count": 1}
    package = next(p for p in client.post(f"{API}/quotes", json=body).json()["packages"] if p["code"] == plan)
    body.update(booking_type="planli", expected_total=package["total"], payment_plan=plan, passenger_name="Bob Lee",
                accept_disclosure=True, accept_distance_sales=True, locale="en", passengers=passenger_list(2))
    customer = otp_login(client, random_phone())
    r = client.post(f"{API}/me/bookings", headers=customer, json=body)
    assert r.status_code == 201, r.text
    pay(client, customer, r.json()["booking_code"])
    return customer, r.json()["booking_code"]
