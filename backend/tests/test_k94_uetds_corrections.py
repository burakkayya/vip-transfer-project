"""K-94: seferEkle'nin sonucu bilinmediğinde çift sefer açılmaması ve admin yolcu kimliği düzeltmesi."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app.errors import ServiceUnavailable
from app.models import AuditLog, BookingLeg, BookingPassenger, UetdsSubmission
from app.models.enums import LegStatus
from app.providers import uetds
from app.services import jobs
from app.services import uetds as uetds_service
from tests.conftest import passenger_list, random_phone, staff_headers  # noqa: F401
from tests.test_api_driver_admin import ops  # noqa: F401 - fikstür
from tests.test_k94_uetds import (  # noqa: F401 - fikstürler ve yardımcılar
    API, VALID_TC, _assigned, _booking, _detail, _driver, _leg_ops, _mine, _op, _paid, _reassign, _soap, _soap_err,
    _soap_ok, _sub, _trip, alarms, fake_uetds,
)

# --- Sağlayıcı: hangi hata "sefer açılmış olabilir" demektir ------------------------


def _raise(exc_type):
    def handler(request):
        raise exc_type("ağ", request=request)
    return handler


@pytest.mark.parametrize("handler", [
    _raise(httpx.ReadTimeout), _raise(httpx.RemoteProtocolError), _raise(httpx.ReadError),
    lambda r: httpx.Response(500, text="iç hata"), lambda r: httpx.Response(504, text=""),
    lambda r: httpx.Response(503, text="bakım"), lambda r: httpx.Response(408, text=""),
    lambda r: httpx.Response(200, text="html değil xml"), lambda r: httpx.Response(200, text=_soap_ok(_op(r), ref="")),
])
def test_soap_create_unknown_outcome_is_uncertain(handler):
    with pytest.raises(uetds.UetdsUncertain):
        _soap(handler).create(_trip())


@pytest.mark.parametrize("handler", [
    _raise(httpx.ConnectError), _raise(httpx.ConnectTimeout), lambda r: httpx.Response(429, text=""),
])
def test_soap_create_not_processed_is_retryable(handler):
    with pytest.raises(ServiceUnavailable) as exc:
        _soap(handler).create(_trip())
    assert not isinstance(exc.value, uetds.UetdsUncertain)


def test_soap_create_failed_rollback_reports_open_trip():
    def handler(request):
        if _op(request) == uetds.OP_ADD_TRIP:
            return httpx.Response(200, text=_soap_ok(_op(request)))
        if _op(request) == uetds.OP_CANCEL_TRIP:
            return httpx.Response(503, text="")
        return httpx.Response(200, text=_soap_err(_op(request), "personel hatalı"))

    with pytest.raises(uetds.UetdsTripLeftOpen) as exc:
        _soap(handler).create(_trip())
    assert exc.value.trip_ref == "998877" and isinstance(exc.value.error, uetds.UetdsRejected)


def _crash_on(fake, leg):
    """Bu bacağın gönderiminde işçi çöker (sonuç yazılamaz); eski `create`'i döner."""
    real = fake.create

    def create(trip):
        if trip.ref == str(leg.id):
            raise Crash
        return real(trip)

    fake.create = create
    return real


class Crash(BaseException):
    pass


def _fail_on(fake, leg, error) -> None:
    """Yalnızca bu bacağın sonraki gönderimi `error` alır (`fail_next`'i önceki testlerin bacakları tüketebilir)."""
    real = fake.create

    def create(trip):
        if trip.ref == str(leg.id):
            fake.create = real
            raise error
        return real(trip)

    fake.create = create


# --- Görev: çift sefer açılmaz --------------------------------------------------------


@pytest.fixture
def sent(client, db, ops, fake_uetds, alarms):  # noqa: F811
    """Atanmış bacak ve bildirim penceresindeki an."""
    _, code, leg = _assigned(client, db, ops, _driver(client, db, ops))
    return code, leg, leg.pickup_at - timedelta(minutes=110)


def _uncertain(db, fake, leg, now):
    _fail_on(fake, leg, uetds.UetdsUncertain("U-ETDS yanıt vermedi"))
    jobs.submit_uetds(db, now)
    assert _sub(db, leg.id).last_error == uetds_service.UNCERTAIN


def test_uncertain_create_is_never_repeated(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    code, leg, now = sent
    _uncertain(db, fake_uetds, leg, now)
    second = _driver(client, db, ops)
    jobs.submit_uetds(db, now + timedelta(minutes=10))
    _reassign(db, leg.id, second)  # yeni atama da kendiliğinden ikinci sefer açmaz
    jobs.submit_uetds(db, now + timedelta(minutes=20))
    sub = _sub(db, leg.id)
    assert _leg_ops(fake_uetds, leg.id) == []
    assert sub.status == "hata" and sub.last_error == uetds_service.UNCERTAIN and sub.next_attempt_at is None
    mine = _mine(alarms, leg.booking_id, "uetds_submit_failed")
    assert len(mine) == 1 and mine[0]["level"] == "error"
    r = client.post(f"{API}/admin/legs/{leg.id}/uetds/retry", headers=ops)
    assert r.status_code == 409 and r.json()["error"]["code"] == "uetds_needs_check", r.text
    d = _detail(client, ops, str(leg.booking_id))["uetds"][0]
    assert d["error"] == "sonuc_belirsiz" and d["resolvable"] is True


def test_resolve_not_found_creates_once(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    code, leg, now = sent
    _uncertain(db, fake_uetds, leg, now)
    url = f"{API}/admin/legs/{leg.id}/uetds/resolve"
    assert client.post(url, headers=staff_headers(client, db, ["destek"]), json={"not_found": True}).status_code == 403
    for bad in ({}, {"not_found": False}, {"trip_ref": "123", "not_found": True}, {"trip_ref": "<x>"}):
        assert client.post(url, headers=ops, json=bad).status_code == 422, bad
    assert client.post(url, headers=ops, json={"not_found": True}).status_code == 200
    # Admin ucu gerçek saati yazar; görev o andan önceki `now` ile de çalışabilsin.
    _sub(db, leg.id).next_attempt_at = now
    db.commit()
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    jobs.submit_uetds(db, now + timedelta(minutes=2))
    assert _leg_ops(fake_uetds, leg.id) == ["create"] and _sub(db, leg.id).status == "gonderildi"
    assert client.post(url, headers=ops, json={"not_found": True}).status_code == 409


def test_resolve_with_ref_closes_found_trip_then_recreates(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    code, leg, now = sent
    _uncertain(db, fake_uetds, leg, now)
    r = client.post(f"{API}/admin/legs/{leg.id}/uetds/resolve", headers=ops, json={"trip_ref": "998877"})
    assert r.status_code == 200, r.text
    _sub(db, leg.id).next_attempt_at = now
    db.commit()
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    assert "998877" in fake_uetds.cancelled  # yarım (personelsiz, yolcusuz) sefer kapatılır
    sub = _sub(db, leg.id)
    assert _leg_ops(fake_uetds, leg.id) == ["create"] and sub.status == "gonderildi" and sub.trip_ref != "998877"
    log = db.scalar(select(AuditLog).where(AuditLog.action == "uetds.resolve", AuditLog.entity_id == str(leg.id)))
    assert log.changes["trip_ref"] == "998877"


def test_uncertain_survives_booking_cancel_and_found_trip_is_cancelled(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    code, leg, now = sent
    _uncertain(db, fake_uetds, leg, now)
    r = client.post(f"{API}/admin/bookings/{leg.booking_id}/cancel", headers=ops, json={"reason": "test iptali"})
    assert r.status_code == 200, r.text
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    assert _sub(db, leg.id).last_error == uetds_service.UNCERTAIN  # açık kalmış olabilecek sefer unutulmaz
    r = client.post(f"{API}/admin/legs/{leg.id}/uetds/resolve", headers=ops, json={"trip_ref": "998877"})
    assert r.status_code == 200, r.text
    _sub(db, leg.id).next_attempt_at = now
    db.commit()
    jobs.submit_uetds(db, now + timedelta(minutes=2))
    assert "998877" in fake_uetds.cancelled and _sub(db, leg.id).status == "iptal"
    assert _leg_ops(fake_uetds, leg.id) == []


def test_resolve_not_found_on_cancelled_leg_closes_record(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    code, leg, now = sent
    _uncertain(db, fake_uetds, leg, now)
    client.post(f"{API}/admin/bookings/{leg.booking_id}/cancel", headers=ops, json={"reason": "test iptali"})
    r = client.post(f"{API}/admin/legs/{leg.id}/uetds/resolve", headers=ops, json={"not_found": True})
    assert r.status_code == 200 and r.json()["status"] == "iptal", r.text


def test_crashed_create_is_not_repeated(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    """Gönderim sürerken işçi çöktü (sonuç yazılamadı): kira dolunca yeni sefer açılmaz, kontrol istenir."""
    code, leg, now = sent
    real = _crash_on(fake_uetds, leg)
    with pytest.raises(Crash):
        jobs.submit_uetds(db, now)
    db.rollback()
    fake_uetds.create = real
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    assert _sub(db, leg.id).last_error == uetds_service.IN_FLIGHT  # kira sürüyor
    jobs.submit_uetds(db, now + timedelta(minutes=30))
    assert _sub(db, leg.id).last_error == uetds_service.UNCERTAIN and _leg_ops(fake_uetds, leg.id) == []
    assert len(_mine(alarms, leg.booking_id, "uetds_submit_failed")) == 1


@pytest.mark.parametrize("prior", ["retry", "recreate"])
def test_crash_in_later_create_is_not_repeated(client, db, ops, fake_uetds, alarms, sent, prior):  # noqa: F811
    """İlk gönderim dışındaki açmalarda da (hatadan sonra yeniden deneme, sürücü değişimi) çökme belirsizdir."""
    code, leg, now = sent
    if prior == "retry":
        _fail_on(fake_uetds, leg, ServiceUnavailable("U-ETDS yanıt vermedi"))
        jobs.submit_uetds(db, now)
    else:
        jobs.submit_uetds(db, now)
        _reassign(db, leg.id, _driver(client, db, ops))
    before = len(_leg_ops(fake_uetds, leg.id))
    real = _crash_on(fake_uetds, leg)
    with pytest.raises(Crash):
        jobs.submit_uetds(db, now + timedelta(minutes=6))
    db.rollback()
    fake_uetds.create = real
    jobs.submit_uetds(db, now + timedelta(minutes=30))
    assert _sub(db, leg.id).last_error == uetds_service.UNCERTAIN
    assert len(_leg_ops(fake_uetds, leg.id)) == before + (prior == "recreate")  # yalnızca eski seferin iptali


def test_trip_left_open_is_closed_before_recreate(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    code, leg, now = sent
    _fail_on(fake_uetds, leg, uetds.UetdsTripLeftOpen("YARIM-1", ServiceUnavailable("U-ETDS yanıt vermedi")))
    jobs.submit_uetds(db, now)
    sub = _sub(db, leg.id)
    assert sub.status == "hata" and sub.trip_ref == "YARIM-1"
    jobs.submit_uetds(db, now + timedelta(minutes=6))
    assert "YARIM-1" in fake_uetds.cancelled and _leg_ops(fake_uetds, leg.id) == ["create"]
    assert _sub(db, leg.id).status == "gonderildi"


# --- Admin yolcu kimliği düzeltmesi ----------------------------------------------------


def _pax(db, booking_id) -> list[BookingPassenger]:
    db.expire_all()
    return list(db.scalars(select(BookingPassenger).where(BookingPassenger.booking_id == booking_id)
                           .order_by(BookingPassenger.position)))


def _put(client, headers, booking_id, items):
    return client.put(f"{API}/admin/bookings/{booking_id}/passengers", headers=headers, json={"passengers": items})


def _keep_ids(items) -> list[dict]:
    return [{**p, "position": i, "id_number": None} for i, p in enumerate(items, start=1)]


def test_correct_rejected_passenger_and_resubmit(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    code, leg, now = sent
    _fail_on(fake_uetds, leg, uetds.UetdsRejected("yolcu kimliği hatalı"))
    jobs.submit_uetds(db, now)
    old = [p.id_number for p in _pax(db, leg.booking_id)]
    items = _keep_ids(passenger_list(2))
    items[1]["id_number"] = "p99 887 766"
    r = _put(client, ops, leg.booking_id, items)
    assert r.status_code == 200, r.text
    assert [p["id_number"][-3:] for p in r.json()["passengers"]] == [old[0][-3:], "766"]
    assert "P99887766" not in r.text and old[0] not in r.text and r.json()["resubmitted"] is True
    rows = _pax(db, leg.booking_id)
    assert [p.id_number for p in rows] == [old[0], "P99887766"]

    _sub(db, leg.id).next_attempt_at = now
    db.commit()
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    sub = _sub(db, leg.id)
    assert sub.status == "gonderildi"
    assert [p.id_number for p in fake_uetds.trips[sub.trip_ref].passengers] == [old[0], "P99887766"]
    log = db.scalar(select(AuditLog).where(AuditLog.action == "booking.passengers_corrected",
                                           AuditLog.entity_id == str(leg.booking_id)))
    assert log.changes == {"passengers": [{"position": 2, "fields": ["id_number"]}]}


def test_correcting_sent_trip_replaces_it(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    code, leg, now = sent
    jobs.submit_uetds(db, now)
    old_ref = _sub(db, leg.id).trip_ref
    same = _keep_ids(passenger_list(2))
    assert _put(client, ops, leg.booking_id, same).status_code == 200  # değişiklik yok: yeniden bildirilmez
    assert _sub(db, leg.id).next_attempt_at is None
    same[0]["last_name"] = "Schmitt"
    assert _put(client, ops, leg.booking_id, same).status_code == 200
    _sub(db, leg.id).next_attempt_at = now
    db.commit()
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    jobs.submit_uetds(db, now + timedelta(minutes=2))
    sub = _sub(db, leg.id)
    assert _leg_ops(fake_uetds, leg.id) == ["create", "cancel", "create"] and old_ref in fake_uetds.cancelled
    assert fake_uetds.trips[sub.trip_ref].passengers[0].last_name == "Schmitt" and sub.status == "gonderildi"


def test_correction_during_submission_is_not_lost(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    code, leg, now = sent
    items = _keep_ids(passenger_list(2))
    items[0]["last_name"] = "Schmitt"
    real = fake_uetds.create
    done = []

    def create_then_correct(trip):
        ref = real(trip)
        if trip.ref == str(leg.id) and not done:
            done.append(_put(client, ops, leg.booking_id, items).status_code)
        return ref

    fake_uetds.create = create_then_correct
    jobs.submit_uetds(db, now)
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    assert done == [200]
    sub = _sub(db, leg.id)
    assert _leg_ops(fake_uetds, leg.id) == ["create", "cancel", "create"]
    assert fake_uetds.trips[sub.trip_ref].passengers[0].last_name == "Schmitt"


def test_correction_does_not_release_uncertain_record(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    code, leg, now = sent
    _uncertain(db, fake_uetds, leg, now)
    items = _keep_ids(passenger_list(2))
    items[0]["last_name"] = "Schmitt"
    assert _put(client, ops, leg.booking_id, items).status_code == 200
    sub = _sub(db, leg.id)
    assert sub.last_error == uetds_service.UNCERTAIN and sub.next_attempt_at is None


def test_correction_after_pickup_keeps_reported_trip(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    """Başlamış yolculuğun geçerli bildirimi iptal edilmez."""
    code, leg, now = sent
    jobs.submit_uetds(db, now)
    b = db.get(BookingLeg, leg.id)
    b.pickup_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    db.commit()
    items = _keep_ids(passenger_list(2))
    items[0]["last_name"] = "Schmitt"
    assert _put(client, ops, leg.booking_id, items).status_code == 200
    sub = _sub(db, leg.id)
    assert sub.next_attempt_at is None and sub.driver_id is not None


def test_correction_validation_and_access(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    code, leg, now = sent
    bid = leg.booking_id
    items = _keep_ids(passenger_list(2))

    def err(body):
        r = _put(client, ops, bid, body)
        return r.status_code, r.json()["error"]["code"]

    assert _put(client, staff_headers(client, db, ["destek"]), bid, items).status_code == 403
    assert _put(client, ops, uuid.uuid4(), items).status_code == 404
    assert err([{**items[0], "position": 3}]) == (400, "passenger_list_mismatch")
    assert _put(client, ops, bid, [items[0], items[0]]).status_code == 422
    tr = [items[0], {**items[1], "nationality": "TR"}]
    assert err(tr) == (400, "passenger_id_required")  # uyruk değişince numara yeniden istenir
    assert err([items[0], {**items[1], "nationality": "TR", "id_number": "12345678901"}]) == (400, "invalid_tc_number")
    assert err([items[0], {**items[1], "id_number": "AB1"}]) == (400, "invalid_passport_number")
    before = [p.last_name for p in _pax(db, bid)]
    assert before == ["Schmidt0", "Schmidt1"]

    client.post(f"{API}/admin/bookings/{bid}/cancel", headers=ops, json={"reason": "test iptali"})
    assert err(items) == (409, "passengers_not_editable")


def test_missing_passengers_can_be_completed(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    """0029 öncesi rezervasyon: eksik satır numarasıyla birlikte eklenir, silme anı ve şifreleme korunur."""
    code, leg, now = sent
    db.delete(_pax(db, leg.booking_id)[1])
    db.commit()
    jobs.submit_uetds(db, now)
    assert _sub(db, leg.id).last_error == "yolcu_listesi_eksik"
    items = _keep_ids(passenger_list(2))
    r = _put(client, ops, leg.booking_id, items)
    assert r.status_code == 400 and r.json()["error"]["details"]["position"] == 2, r.text
    items[1].update(nationality="TR", id_number=VALID_TC)
    assert _put(client, ops, leg.booking_id, items).status_code == 200
    rows = _pax(db, leg.booking_id)
    assert rows[1].purge_at == rows[0].purge_at and rows[1].id_number == VALID_TC
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    assert _sub(db, leg.id).status == "gonderildi"
    assert VALID_TC not in json.dumps([a.changes for a in db.scalars(
        select(AuditLog).where(AuditLog.entity_id == str(leg.booking_id)))])


# --- İnceleme düzeltmeleri ---------------------------------------------------------------


@pytest.mark.parametrize("error", [ServiceUnavailable("U-ETDS yanıt vermedi"), uetds.UetdsRejected("plaka hatalı")])
def test_correction_during_failed_update_reaches_ministry(client, db, ops, fake_uetds, alarms, sent, error):  # noqa: F811
    from app.models import DriverVehicleAssignment

    code, leg, now = sent
    jobs.submit_uetds(db, now)
    other = _driver(client, db, ops)
    db.get(BookingLeg, leg.id).vehicle_id = db.scalar(
        select(DriverVehicleAssignment.vehicle_id).where(DriverVehicleAssignment.driver_id == uuid.UUID(other)))
    db.commit()
    items = _keep_ids(passenger_list(2))
    items[0]["last_name"] = "Schmitt"

    def update(ref, trip):
        assert _put(client, ops, leg.booking_id, items).status_code == 200
        raise error

    fake_uetds.update = update
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    jobs.submit_uetds(db, now + timedelta(minutes=7))
    sub = _sub(db, leg.id)
    assert sub.status == "gonderildi" and fake_uetds.trips[sub.trip_ref].passengers[0].last_name == "Schmitt"
    assert _leg_ops(fake_uetds, leg.id) == ["create", "cancel", "create"]


def test_correction_while_new_driver_lacks_tc_reaches_ministry(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    code, leg, now = sent
    first = str(leg.driver_id)
    jobs.submit_uetds(db, now)
    _reassign(db, leg.id, _driver(client, db, ops, tc=None))
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    assert _sub(db, leg.id).last_error == "surucu_tc_eksik"
    items = _keep_ids(passenger_list(2))
    items[0]["last_name"] = "Schmitt"
    assert _put(client, ops, leg.booking_id, items).status_code == 200
    _reassign(db, leg.id, first)
    jobs.submit_uetds(db, now + timedelta(minutes=2))
    sub = _sub(db, leg.id)
    assert sub.status == "gonderildi" and fake_uetds.trips[sub.trip_ref].passengers[0].last_name == "Schmitt"


def test_only_sent_rows_are_changed(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    """Yalnızca gönderilen yolcu değişir: başka personelin diğer yolcudaki düzeltmesi geri alınmaz."""
    code, leg, now = sent
    items = _keep_ids(passenger_list(2))
    items[0]["last_name"] = "Schmitt"
    assert _put(client, ops, leg.booking_id, [items[0]]).status_code == 200
    items[1]["id_number"] = "P99887766"
    assert _put(client, ops, leg.booking_id, [items[1]]).status_code == 200
    rows = _pax(db, leg.booking_id)
    assert rows[0].last_name == "Schmitt" and rows[1].id_number == "P99887766"


def test_failed_open_trip_is_requeued_after_pickup(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    code, leg, now = sent
    _fail_on(fake_uetds, leg, uetds.UetdsTripLeftOpen("YARIM-2", uetds.UetdsRejected("kimlik hatalı")))
    jobs.submit_uetds(db, now)
    db.get(BookingLeg, leg.id).pickup_at = datetime.now(timezone.utc) - timedelta(minutes=10)
    db.commit()
    items = _keep_ids(passenger_list(2))
    items[0]["id_number"] = "P99887766"
    assert _put(client, ops, leg.booking_id, items).json()["resubmitted"] is True
    db.expire_all()  # uç ayrı oturumda yazdı
    jobs.submit_uetds(db, datetime.now(timezone.utc))
    assert "YARIM-2" in fake_uetds.cancelled and _sub(db, leg.id).status == "gonderildi"


def test_resolve_after_trip_is_over(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    code, leg, now = sent
    _uncertain(db, fake_uetds, leg, now)
    db.get(BookingLeg, leg.id).status = LegStatus.COMPLETED
    db.commit()
    url = f"{API}/admin/legs/{leg.id}/uetds/resolve"
    r = client.post(url, headers=ops, json={"trip_ref": "998877"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "uetds_trip_over", r.text
    assert _sub(db, leg.id).last_error == uetds_service.UNCERTAIN  # kontrol düğmesi kaybolmaz
    r = client.post(url, headers=ops, json={"not_found": True})
    assert r.status_code == 200 and r.json()["status"] == "iptal"


def test_resolve_rejects_foreign_or_different_reference(client, db, ops, fake_uetds, alarms, sent):  # noqa: F811
    code, leg, now = sent
    _uncertain(db, fake_uetds, leg, now)
    _, _, other = _assigned(client, db, ops, _driver(client, db, ops))
    db.add(UetdsSubmission(booking_leg_id=other.id, status="gonderildi", trip_ref="BASKA-1", driver_id=other.driver_id,
                           vehicle_id=other.vehicle_id))
    db.commit()
    url = f"{API}/admin/legs/{leg.id}/uetds/resolve"
    r = client.post(url, headers=ops, json={"trip_ref": "BASKA-1"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "uetds_ref_in_use", r.text
    sub = _sub(db, leg.id)
    sub.trip_ref, sub.last_error = "BILINEN-1", "sefer güncellenemez"
    db.commit()
    r = client.post(url, headers=ops, json={"trip_ref": "998877"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "uetds_ref_mismatch", r.text
    assert client.post(url, headers=ops, json={"not_found": True}).status_code == 200
    log = db.scalar(select(AuditLog).where(AuditLog.action == "uetds.resolve", AuditLog.entity_id == str(leg.id)))
    assert log.changes["previous_trip_ref"] == "BILINEN-1"
