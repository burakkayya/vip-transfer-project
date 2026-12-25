"""K-103: gidiş-dönüşte ayrı iptal, personelin yolculuk değişikliği, fazla yolcu, ek ödeme (aşım ve fiyat farkı)."""

import uuid

from decimal import Decimal

from sqlalchemy import select, update

from app.models import (
    Booking, BookingCharge, BookingLeg, DriverLedger, DriverVehicleAssignment, Payment, Refund, TripUpdate, Vehicle,
)
from app.models.enums import LegStatus
from tests.conftest import booking_body, future, otp_login, passenger_list, pay, random_phone, region_id
from tests.test_api_driver_admin import onboard_driver, ops  # noqa: F401 - fikstür
from tests.test_k101_operations import _clean_pool, _event  # noqa: F401 - fikstür
from tests.test_k79_daily_completion import _book as _book_daily
from tests.test_k79_daily_completion import _job, backdate_start
from tests.trip_clock import make_due

API = "/api/v1"


def _b(db, code) -> Booking:
    db.expire_all()
    return db.scalar(select(Booking).where(Booking.booking_code == code))


def _new(client, **kw):
    customer = otp_login(client, random_phone())
    r = client.post(f"{API}/me/bookings", headers=customer, json=booking_body(client, **kw))
    assert r.status_code == 201, r.text
    code = r.json()["booking_code"]
    pay(client, customer, code)
    return customer, code


def _refunds(db, code) -> list[Refund]:
    return list(db.scalars(select(Refund).join(Refund.payment).where(Payment.booking_id == _b(db, code).id)
                           .order_by(Refund.created_at)))


def _customer_codes(db, code):
    db.expire_all()
    return [u.code for u in db.scalars(select(TripUpdate).join(BookingLeg, TripUpdate.booking_leg_id == BookingLeg.id)
                                       .join(Booking).where(Booking.booking_code == code, TripUpdate.recipient_type == "customer")
                                       .order_by(TripUpdate.created_at))]


# --- 57 gidiş-dönüş ------------------------------------------------------------------------


def test_round_trip_leg_is_cancelled_alone_and_discount_is_taken_back(client, db):
    customer, code = _new(client, hours_ahead=30, round_trip=True)
    legs = _b(db, code).legs
    out_leg, back_leg, back_price, out_price = legs[0].id, legs[1].id, legs[1].leg_price, legs[0].leg_price
    share = (out_price * 5 / Decimal(95)).quantize(Decimal("0.01"))
    q = client.get(f"{API}/me/bookings/{code}/legs/{back_leg}/cancellation", headers=customer).json()
    assert q["refund_percent"] == 100  # dönüş kendi saatine göre
    assert abs(Decimal(q["discount_removed"]) - share) <= Decimal("5")
    assert Decimal(q["refund_amount"]) == back_price - Decimal(q["discount_removed"])
    assert Decimal(q["discount_removed"]) > 0

    r = client.post(f"{API}/me/bookings/{code}/legs/{back_leg}/cancel", headers=customer, json={})
    assert r.status_code == 200, r.text
    assert [x["status"] for x in r.json()["legs"]] == ["beklemede", "iptal"]
    assert r.json()["status"] == "onaylandi"
    refund = _refunds(db, code)[0]
    assert refund.amount == Decimal(q["refund_amount"])
    # Kalan gidiş artık tek yön fiyatıyla sayılır: sonradan iptalinde düşülen indirim tabana döner.
    kept = _b(db, code).legs[0].leg_price
    assert kept == out_price + Decimal(q["discount_removed"])
    full = client.get(f"{API}/me/bookings/{code}/cancellation", headers=customer).json()
    assert full["refund_percent"] == 50 and Decimal(full["refund_amount"]) == (kept / 2).quantize(Decimal("0.01"))
    assert out_leg


def test_round_trip_full_cancel_uses_each_legs_own_time_without_discount_cut(client, db):
    customer, code = _new(client, hours_ahead=12, round_trip=True)
    back_price = _b(db, code).legs[1].leg_price
    q = client.get(f"{API}/me/bookings/{code}/cancellation", headers=customer).json()
    assert Decimal(q["refund_amount"]) == back_price  # gidiş 24 saatten yakın %0, dönüş %100
    assert client.post(f"{API}/me/bookings/{code}/cancel", headers=customer, json={}).status_code == 200
    assert _refunds(db, code)[0].amount == back_price


def test_one_way_leg_cannot_use_leg_cancel(client, db):
    customer, code = _new(client, hours_ahead=72)
    leg = _b(db, code).legs[0].id
    r = client.post(f"{API}/me/bookings/{code}/legs/{leg}/cancel", headers=customer, json={})
    assert r.status_code == 400 and r.json()["error"]["code"] == "not_daily"


# --- 8 personel değişikliği ----------------------------------------------------------------


def test_staff_moves_pickup_and_address_and_collects_difference(client, db, ops, sms_outbox):  # noqa: F811
    customer, code = _new(client, hours_ahead=72)
    driver, _ = onboard_driver(client, ops, online=False)
    leg_id = _job(client, driver, code)["leg_id"]
    assert client.post(f"{API}/driver/jobs/{leg_id}/accept", headers=driver).status_code == 200
    b = _b(db, code)
    bid, price, old_pickup = b.id, b.legs[0].leg_price, b.legs[0].pickup_at
    body = {"pickup_at": future(80), "dropoff": {"region_id": region_id(client, "alanya"), "address": "Yeni Otel"}}
    p = client.post(f"{API}/admin/bookings/{bid}/legs/{leg_id}/change/preview", headers=ops, json=body)
    assert p.status_code == 200, p.text
    diff = Decimal(p.json()["difference"])
    assert diff > 0 and Decimal(p.json()["old_price"]) == price

    r = client.post(f"{API}/admin/bookings/{bid}/legs/{leg_id}/change", headers=ops,
                    json={**body, "reason": "müşteri aradı", "charge_amount": str(diff)})
    assert r.status_code == 200, r.text
    b = _b(db, code)
    leg = b.legs[0]
    assert leg.dropoff_region.code == "alanya" and leg.dropoff_address == "Yeni Otel"
    assert leg.pickup_at > old_pickup and leg.refund_pickup_at == old_pickup
    assert leg.leg_price == price  # sözleşme fiyatı değişmez; fark ayrı ödemedir
    assert leg.driver_id is not None  # şoför uygun, işte kalır
    updates = [u["code"] for u in client.get(f"{API}/driver/updates", headers=driver).json()]
    assert "job_changed" in updates
    codes = _customer_codes(db, code)
    assert "booking_changed" in codes and "change_charge" in codes

    mine = client.get(f"{API}/me/bookings/{code}", headers=customer).json()
    charge = mine["charges"][0]
    assert charge["kind"] == "change_difference" and Decimal(charge["amount"]) == diff and charge["payable"]
    _pay_charge(client, customer, code, charge["id"])
    assert client.get(f"{API}/me/bookings/{code}", headers=customer).json()["charges"][0]["status"] == "odendi"
    # Şoförün payı yolculuk bitince eklenir.
    assert not db.scalars(select(DriverLedger).where(DriverLedger.booking_leg_id == leg.id)).all()
    # İptalde fark da aynı oranla iade edilir (ilk alışa göre 72 saat: %100).
    assert client.post(f"{API}/me/bookings/{code}/cancel", headers=customer, json={}).status_code == 200
    assert sorted(x.amount for x in _refunds(db, code)) == sorted([price, diff])


def _pay_charge(client, customer, code, charge_id, status="success"):
    r = client.post(f"{API}/me/bookings/{code}/charges/{charge_id}/payments", headers=customer)
    assert r.status_code == 200, r.text
    oid = r.json()["iframe_url"].rsplit("/", 1)[1]
    assert client.post(f"{API}/payments/fake/{oid}/complete", data={"status": status}).status_code == 200


def test_change_releases_driver_who_no_longer_fits_and_upgrades_vehicle(client, db, ops):  # noqa: F811
    _, code = _new(client, hours_ahead=72)
    driver, _ = onboard_driver(client, ops, online=False)
    leg_id = _job(client, driver, code)["leg_id"]
    client.post(f"{API}/driver/jobs/{leg_id}/accept", headers=driver)
    bid = _b(db, code).id
    r = client.post(f"{API}/admin/bookings/{bid}/legs/{leg_id}/change", headers=ops,
                    json={"vehicle_type_code": "minibus", "passenger_count": 10, "reason": "10 kişi oldular"})
    assert r.status_code == 200, r.text
    b = _b(db, code)
    assert b.vehicle_type.code == "minibus" and b.passenger_count == 10
    assert b.legs[0].driver_id is None and b.legs[0].status is LegStatus.PENDING
    assert "extra_passengers_form" in _customer_codes(db, code)


def test_change_is_validated(client, db, ops):  # noqa: F811
    _, code = _new(client, hours_ahead=72, round_trip=True)
    b = _b(db, code)
    url = f"{API}/admin/bookings/{b.id}/legs/{b.legs[0].id}/change"
    assert client.post(url, headers=ops, json={"reason": "boş"}).json()["error"]["code"] == "nothing_to_change"
    late = client.post(url, headers=ops, json={"reason": "geç", "pickup_at": future(72 + 24 * 5 + 1)})
    assert late.json()["error"]["code"] == "invalid_return_time"
    many = client.post(url, headers=ops, json={"reason": "çok kişi", "passenger_count": 30})
    assert many.json()["error"]["code"] == "capacity_exceeded"
    support = client.post(url, json={"reason": "yetkisiz", "pickup_at": future(80)})
    assert support.status_code == 401


# --- 37 fazla yolcu --------------------------------------------------------------------------


def test_driver_reports_more_passengers_customer_fills_form(client, db, ops):  # noqa: F811
    customer, code = _new(client, hours_ahead=30)
    driver, _ = onboard_driver(client, ops, online=False)
    leg_id = _job(client, driver, code)["leg_id"]
    client.post(f"{API}/driver/jobs/{leg_id}/accept", headers=driver)
    less = client.post(f"{API}/driver/trips/{leg_id}/passenger-count", headers=driver, json={"count": 2})
    assert less.status_code == 400 and less.json()["error"]["code"] == "not_more_passengers"
    r = client.post(f"{API}/driver/trips/{leg_id}/passenger-count", headers=driver, json={"count": 4})
    assert r.status_code == 200 and r.json()["fits"] is True, r.text
    mine = client.get(f"{API}/me/bookings/{code}", headers=customer).json()
    assert mine["passenger_count"] == 4 and mine["missing_passengers"] == 2
    assert "extra_passengers_form" in _customer_codes(db, code)
    url = f"{API}/me/bookings/{code}/passengers"
    assert client.post(url, headers=customer, json={"passengers": passenger_list(1)}).status_code == 400
    done = client.post(url, headers=customer, json={"passengers": passenger_list(2)})
    assert done.status_code == 200 and done.json()["missing_passengers"] == 0, done.text
    assert len(_b(db, code).passengers) == 4
    assert not _b(db, code).legs[0].booking.system_total_amount  # ek ücret yok
    again = client.post(url, headers=customer, json={"passengers": passenger_list(1)})
    assert again.status_code == 409


def test_too_many_passengers_go_to_staff(client, db, ops):  # noqa: F811
    customer, code = _new(client, hours_ahead=30)
    driver, _ = onboard_driver(client, ops, online=False)
    leg_id = _job(client, driver, code)["leg_id"]
    client.post(f"{API}/driver/jobs/{leg_id}/accept", headers=driver)
    r = client.post(f"{API}/driver/trips/{leg_id}/passenger-count", headers=driver, json={"count": 12})
    assert r.status_code == 200 and r.json()["fits"] is False
    b = _b(db, code)
    assert b.passenger_count == 2
    issues = client.get(f"{API}/admin/trip-issues", headers=ops).json()
    assert any(i["kind"] == "extra_passengers" and i["booking_code"] == code for i in issues)
    assert "extra_passengers_form" not in _customer_codes(db, code)


def test_bigger_vehicle_is_sent_while_driver_waits_at_pickup(client, db, ops):  # noqa: F811
    _, code = _new(client, hours_ahead=30)
    driver, _ = onboard_driver(client, ops, online=False)
    leg_id = _job(client, driver, code)["leg_id"]
    client.post(f"{API}/driver/jobs/{leg_id}/accept", headers=driver)
    make_due(db, leg_id, 20)
    for e in ("yola_cikti", "vardi"):
        assert _event(client, driver, leg_id, e).status_code == 200
    client.post(f"{API}/driver/trips/{leg_id}/passenger-count", headers=driver, json={"count": 12})
    bigger, bigger_id = onboard_driver(client, ops, vehicle_type="minibus", online=False)
    own = select(DriverVehicleAssignment.vehicle_id).where(DriverVehicleAssignment.driver_id == uuid.UUID(bigger_id))
    db.execute(update(Vehicle).where(Vehicle.id.in_(own)).values(capacity=16))
    db.commit()
    url = f"{API}/admin/bookings/{_b(db, code).id}/legs/{leg_id}/change"
    # Yola çıkıldıktan sonra saat ve adres değişmez; yalnızca araç ve kişi sayısı.
    late = client.post(url, headers=ops, json={"reason": "saat", "pickup_at": future(40)})
    assert late.status_code == 409 and late.json()["error"]["code"] == "leg_not_changeable"
    r = client.post(url, headers=ops, json={"vehicle_type_code": "minibus", "passenger_count": 12, "reason": "12 kişi"})
    assert r.status_code == 200, r.text
    b = _b(db, code)
    assert b.vehicle_type.code == "minibus" and b.passenger_count == 12
    assert b.legs[0].status is LegStatus.ARRIVED and b.legs[0].driver_id is not None  # yeni araç atanana kadar bekler
    info = client.get(f"{API}/admin/dispatch/legs/{leg_id}/replacement", headers=ops).json()
    pick = next(c for c in info["candidates"] if c["driver_id"] == bigger_id)
    done = client.post(f"{API}/admin/dispatch/legs/{leg_id}/replace-driver", headers=ops, json={
        "driver_id": bigger_id, "vehicle_id": pick["vehicle_id"], "reason": "Büyük araç"})
    assert done.status_code == 200, done.text
    assert str(_b(db, code).legs[0].driver_id) == bigger_id


# --- 60 günlük aşım --------------------------------------------------------------------------


def test_daily_overage_is_approved_paid_and_shared_with_driver(client, db, ops):  # noqa: F811
    customer = otp_login(client, random_phone())
    code = _book_daily(client, customer, days=1).json()["booking_code"]
    pay(client, customer, code)
    driver, _ = onboard_driver(client, ops, online=False)
    leg_id = _job(client, driver, code)["leg_id"]
    client.post(f"{API}/driver/jobs/{leg_id}/accept", headers=driver)
    make_due(db, leg_id)
    kemer = next(x for x in client.get(f"{API}/regions").json() if x["code"] == "kemer")
    point = {"lat": float(kemer["latitude"]), "lng": float(kemer["longitude"])}
    for event in ("yola_cikti", "vardi", "basladi"):
        assert client.post(f"{API}/driver/trips/{leg_id}/events", headers=driver,
                           json={"event": event, **point}).status_code == 200
    backdate_start(db, leg_id, 11 * 60 + 20)
    assert client.post(f"{API}/driver/trips/{leg_id}/events", headers=driver, json={"event": "bitti", **point}).status_code == 200
    b = _b(db, code)
    charge = db.scalar(select(BookingCharge).where(BookingCharge.booking_id == b.id))
    assert charge.status == "onay_bekliyor" and charge.amount == b.daily_rate.extra_hour_price * 2
    # Km sonradan girilince onay bekleyen tutar yenilenir; müşteri onaydan önce görmez.
    client.post(f"{API}/driver/trips/{leg_id}/day-report", headers=driver, json={"km_used": 210})
    db.expire_all()
    expected = b.daily_rate.extra_hour_price * 2 + b.daily_rate.extra_km_price * (210 - b.daily_rate.full_day_km)
    assert db.get(BookingCharge, charge.id).amount == expected
    assert client.get(f"{API}/me/bookings/{code}", headers=customer).json()["charges"] == []

    r = client.post(f"{API}/admin/charges/{charge.id}/approve", headers=ops, json={})
    assert r.status_code == 200, r.text
    assert "overage_charge" in _customer_codes(db, code)
    _pay_charge(client, customer, code, charge.id, "failed")
    assert client.get(f"{API}/me/bookings/{code}", headers=customer).json()["charges"][0]["payable"] is True
    _pay_charge(client, customer, code, charge.id)
    entry = db.scalar(select(DriverLedger).where(DriverLedger.booking_leg_id == uuid.UUID(leg_id),
                                                 DriverLedger.kind == "extra"))
    db.expire_all()
    rate = _b(db, code).commission_rate
    assert entry.gross_amount == expected and entry.net_amount == expected - (expected * rate).quantize(Decimal("0.01"))
    paid_again = client.post(f"{API}/me/bookings/{code}/charges/{charge.id}/payments", headers=customer)
    assert paid_again.status_code == 409


def test_staff_can_reject_overage_and_other_customer_cannot_pay(client, db, ops):  # noqa: F811
    customer, code = _new(client, hours_ahead=72)
    b = _b(db, code)
    r = client.post(f"{API}/admin/bookings/{b.id}/legs/{b.legs[0].id}/change", headers=ops,
                    json={"pickup_at": future(75), "reason": "saat", "charge_amount": "15.00"})
    assert r.status_code == 200, r.text
    charge = client.get(f"{API}/me/bookings/{code}", headers=customer).json()["charges"][0]
    other = otp_login(client, random_phone())
    assert client.post(f"{API}/me/bookings/{code}/charges/{charge['id']}/payments", headers=other).status_code == 404
    assert client.post(f"{API}/admin/charges/{charge['id']}/cancel", headers=ops, json={"reason": "vazgeçildi"}
                       ).status_code == 200
    assert client.get(f"{API}/me/bookings/{code}", headers=customer).json()["charges"] == []
    assert client.post(f"{API}/me/bookings/{code}/charges/{charge['id']}/payments", headers=customer).status_code == 409




# --- İnceleme düzeltmeleri: fark yolculuklara paylaşılır ------------------------------------------------------


def _upgrade_round_trip(client, db, ops, amount="40.00"):  # noqa: F811
    customer, code = _new(client, hours_ahead=72, round_trip=True)
    b = _b(db, code)
    bid, legs = b.id, [leg.id for leg in b.legs]
    r = client.post(f"{API}/admin/bookings/{bid}/legs/{legs[0]}/change", headers=ops,
                    json={"vehicle_type_code": "vip_van", "reason": "daha büyük araç", "charge_amount": amount})
    assert r.status_code == 200, r.text
    charges = client.get(f"{API}/me/bookings/{code}", headers=customer).json()["charges"]
    assert [x["amount"] for x in charges] == [amount], "müşteri tek ödeme görür"
    return customer, code, bid, legs, charges[0]["id"]


def _shares(db, charge_id) -> dict:
    db.expire_all()
    return {s.booking_leg_id: s.amount for s in db.get(BookingCharge, uuid.UUID(charge_id)).shares}


def test_vehicle_difference_is_refunded_per_leg(client, db, ops):  # noqa: F811
    customer, code, _bid, legs, charge_id = _upgrade_round_trip(client, db, ops)
    share = _shares(db, charge_id)
    assert set(share) == set(legs) and sum(share.values()) == Decimal("40.00") and min(share.values()) > 0
    _pay_charge(client, customer, code, charge_id)
    # Yalnız dönüş iptal: dönüşün payı iade edilir, gidişinki kalır.
    r = client.post(f"{API}/me/bookings/{code}/legs/{legs[1]}/cancel", headers=customer, json={})
    assert r.status_code == 200, r.text
    assert share[legs[1]] in [x.amount for x in _refunds(db, code)]
    assert db.get(BookingCharge, uuid.UUID(charge_id)).status == "odendi"
    r = client.post(f"{API}/me/bookings/{code}/cancel", headers=customer, json={})
    assert r.status_code == 200, r.text
    amounts = [x.amount for x in _refunds(db, code)]
    assert share[legs[0]] in amounts and Decimal("40.00") not in amounts
    db.expire_all()
    assert db.get(BookingCharge, uuid.UUID(charge_id)).status == "iade"


def test_unpaid_difference_shrinks_when_one_leg_is_cancelled(client, db, ops):  # noqa: F811
    customer, code, _bid, legs, charge_id = _upgrade_round_trip(client, db, ops)
    share = _shares(db, charge_id)
    # Eski sayfa açık kalmış olabilir: fazla ödenen kısım geri verilir.
    r = client.post(f"{API}/me/bookings/{code}/charges/{charge_id}/payments", headers=customer)
    oid = r.json()["iframe_url"].rsplit("/", 1)[1]
    assert client.post(f"{API}/me/bookings/{code}/legs/{legs[0]}/cancel", headers=customer, json={}).status_code == 200
    db.expire_all()
    charge = db.get(BookingCharge, uuid.UUID(charge_id))
    assert charge.status == "odeme_bekliyor" and charge.amount == share[legs[1]] and charge.booking_leg_id == legs[1]
    assert client.post(f"{API}/payments/fake/{oid}/complete", data={"status": "success"}).status_code == 200
    db.expire_all()
    assert db.get(BookingCharge, uuid.UUID(charge_id)).status == "odendi"
    assert share[legs[0]] in [x.amount for x in _refunds(db, code)]


def test_vehicle_difference_is_paid_to_each_legs_driver(client, db, ops):  # noqa: F811
    from datetime import datetime, timezone

    from app.services import charges

    customer, code, _bid, legs, charge_id = _upgrade_round_trip(client, db, ops)
    share = _shares(db, charge_id)
    _pay_charge(client, customer, code, charge_id)
    drivers = [uuid.UUID(onboard_driver(client, ops, online=False)[1]) for _ in legs]
    for leg_id, driver_id in zip(legs, drivers):
        leg = db.get(BookingLeg, leg_id)
        leg.driver_id, leg.status = driver_id, LegStatus.COMPLETED
        db.flush()
        for _ in range(2):  # ikinci çağrı yeniden yazmaz
            charges.post_driver_shares(db, leg, datetime.now(timezone.utc))
    db.commit()
    rate = _b(db, code).commission_rate
    rows = {x.driver_id: x.gross_amount for x in db.scalars(
        select(DriverLedger).where(DriverLedger.booking_leg_id.in_(legs), DriverLedger.kind.like("extra%")))}
    assert rows == {drivers[0]: share[legs[0]], drivers[1]: share[legs[1]]} and rate > 0
    # Tam iadede iki şoförün payı da geri alınır.
    r = client.post(f"{API}/admin/charges/{charge_id}/refund", headers=ops, json={"reason": "yanlış fark"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert {x.status.value for x in db.scalars(select(DriverLedger).where(
        DriverLedger.booking_leg_id.in_(legs), DriverLedger.kind.like("extra%")))} == {"iptal"}


def test_repeated_change_request_does_not_charge_twice(client, db, ops):  # noqa: F811
    customer, code = _new(client, hours_ahead=72)
    b = _b(db, code)
    url = f"{API}/admin/bookings/{b.id}/legs/{b.legs[0].id}/change"
    body = {"pickup_at": future(80), "dropoff": {"region_id": region_id(client, "alanya"), "address": "Yeni Otel"},
            "reason": "müşteri aradı", "charge_amount": "25.00"}
    assert client.post(url, headers=ops, json=body).status_code == 200
    again = client.post(url, headers=ops, json=body)
    assert again.status_code == 400 and again.json()["error"]["code"] == "nothing_to_change"
    assert len(client.get(f"{API}/me/bookings/{code}", headers=customer).json()["charges"]) == 1
