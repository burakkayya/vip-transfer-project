"""K-101 şoför ve operasyon uyarıları: gecikme, sorun bildirimi ve yolda değişim, işi bırakma, yeni iş bildirimi,
bitirilmeyen yolculuk, araç belgesi, rötar çakışması."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from app.models import BookingLeg, Document, DriverLedger, Incident, TripIssue, TripUpdate, Vehicle
from app.models.enums import DocumentOwner, LegStatus, VehicleStatus
from app.services import jobs
from tests.test_api_driver_admin import onboard_driver, ops  # noqa: F401 - fikstür
from tests.test_trips import _accepted, _event, _job, _paid_booking, _region, _updates
from tests.trip_clock import make_due, relaxed_trip_clock  # noqa: F401 - fikstür

API = "/api/v1"


@pytest.fixture(autouse=True)
def _clean_pool(db_app):
    from app.db import SessionLocal

    with SessionLocal() as s:
        s.execute(update(BookingLeg).where(BookingLeg.status.not_in([LegStatus.COMPLETED, LegStatus.CANCELLED]))
                  .values(status=LegStatus.CANCELLED))
        s.commit()


def _now():
    return datetime.now(timezone.utc)


def _leg(db, leg_id) -> BookingLeg:
    db.expire_all()
    return db.get(BookingLeg, uuid.UUID(str(leg_id)))


def _watch(db, now=None):
    from app.services import ops_watch

    n = ops_watch.run(db, now or _now())
    db.commit()
    return n


def _alarms(db, code, leg_id):
    from app.models import IncidentOccurrence

    db.expire_all()
    rows = db.scalars(select(IncidentOccurrence).join(Incident).where(Incident.code == code)).all()
    return [r for r in rows if str(leg_id) in str(r.context)]


# --- 39 gecikme ---------------------------------------------------------------------------


def test_late_driver_is_reminded_then_staff_alarmed_then_customer_told(client, db, ops):
    driver, customer, code, leg_id = _accepted(client, ops)
    make_due(db, leg_id, 100)
    _watch(db)
    assert "depart_reminder" not in _updates(client, driver, "driver")

    make_due(db, leg_id, 85)
    _watch(db)
    _watch(db)
    assert _updates(client, driver, "driver").count("depart_reminder") == 1
    assert not _alarms(db, "driver_not_departed", leg_id)

    make_due(db, leg_id, 40)
    _watch(db)
    _watch(db)
    assert len(_alarms(db, "driver_not_departed", leg_id)) == 1
    assert "driver_late" not in _updates(client, customer)

    make_due(db, leg_id, -1)
    _watch(db)
    _watch(db)
    assert _updates(client, customer).count("driver_late") == 1


def test_departed_driver_gets_no_late_warning(client, db, ops):
    driver, customer, code, leg_id = _accepted(client, ops)
    make_due(db, leg_id, 60)
    assert _event(client, driver, leg_id, "yola_cikti").status_code == 200
    _watch(db)
    assert "depart_reminder" not in _updates(client, driver, "driver")


# --- 43 eski şoför ------------------------------------------------------------------------


def test_reassignment_tells_previous_driver(client, db, ops):
    first, _, _, leg_id = _accepted(client, ops)
    _, second_id = onboard_driver(client, ops, online=False)
    r = client.post(f"{API}/admin/dispatch/legs/{leg_id}/assign", headers=ops, json={"driver_id": second_id})
    assert r.status_code == 204, r.text
    assert "job_reassigned" in _updates(client, first, "driver")


# --- 41 yolda arıza -----------------------------------------------------------------------


def test_driver_reports_problem_and_staff_replaces_en_route_driver(client, db, ops):
    first, customer, code, leg_id = _accepted(client, ops)
    make_due(db, leg_id, 60)
    assert _event(client, first, leg_id, "yola_cikti").status_code == 200
    r = client.post(f"{API}/driver/trips/{leg_id}/issues", headers=first,
                    json={"kind": "breakdown", "note": "Lastik patladı", "lat": 36.9, "lng": 30.8})
    assert r.status_code == 201, r.text
    assert len(_alarms(db, "driver_issue", leg_id)) == 1
    open_issues = client.get(f"{API}/admin/trip-issues", headers=ops).json()
    row = next(i for i in open_issues if i["leg_id"] == leg_id)
    assert row["kind"] == "breakdown" and row["note"] == "Lastik patladı" and row["leg_status"] == "yolda"

    second, second_id = onboard_driver(client, ops, online=False)
    r = client.post(f"{API}/admin/dispatch/legs/{leg_id}/assign", headers=ops, json={"driver_id": second_id})
    assert r.status_code == 409 and r.json()["error"]["code"] == "leg_not_assignable"
    r = client.post(f"{API}/admin/dispatch/legs/{leg_id}/replace-driver", headers=ops,
                    json={"driver_id": second_id, "reason": "araç arızası"})
    assert r.status_code == 200, r.text
    leg = _leg(db, leg_id)
    assert str(leg.driver_id) == second_id and leg.status is LegStatus.ASSIGNED
    assert "job_reassigned" in _updates(client, first, "driver")
    assert _updates(client, customer).count("driver_replaced") == 1
    assert not [i for i in client.get(f"{API}/admin/trip-issues", headers=ops).json() if i["leg_id"] == leg_id]
    assert _event(client, first, leg_id, "vardi").status_code == 404
    assert _event(client, second, leg_id, "yola_cikti").status_code == 200


@pytest.mark.usefixtures("relaxed_trip_clock")
def test_breakdown_with_passenger_on_board_is_relayed(client, db, ops):
    first, customer, code, leg_id = _accepted(client, ops)
    for e in ("yola_cikti", "vardi", "basladi"):
        assert _event(client, first, leg_id, e).status_code == 200
    point = (36.75, 30.6)
    client.post(f"{API}/driver/trips/{leg_id}/issues", headers=first,
                json={"kind": "breakdown", "lat": point[0], "lng": point[1]})
    second, second_id = onboard_driver(client, ops, online=False)
    body = {"driver_id": second_id, "reason": "araç arızası"}
    info = client.get(f"{API}/admin/dispatch/legs/{leg_id}/replacement", headers=ops).json()
    assert info["location_known"] is True and info["status"] == "basladi" and float(info["net"]) > 10
    assert second_id in [c["driver_id"] for c in info["candidates"]]
    r = client.post(f"{API}/admin/dispatch/legs/{leg_id}/replace-driver", headers=ops, json=body)
    assert r.status_code == 400 and r.json()["error"]["code"] == "previous_driver_share_required"
    r = client.post(f"{API}/admin/dispatch/legs/{leg_id}/replace-driver", headers=ops,
                    json={**body, "previous_driver_share": "10.00"})
    assert r.status_code == 200, r.text

    trip = client.get(f"{API}/driver/trips/{leg_id}", headers=second).json()
    assert float(trip["pickup_lat"]) == pytest.approx(point[0]) and trip["is_relay"] is True
    for e in ("yola_cikti", "vardi", "basladi"):
        assert _event(client, second, leg_id, e).status_code == 200
    kemer = _region(client, "kemer")
    r = _event(client, second, leg_id, "bitti", (float(kemer["latitude"]), float(kemer["longitude"])))
    assert r.status_code == 200, r.text

    db.expire_all()
    rows = {x.kind: x for x in db.scalars(select(DriverLedger).where(DriverLedger.booking_leg_id == uuid.UUID(leg_id)))}
    assert set(rows) == {"trip", "relay"}
    from app import commission

    leg = _leg(db, leg_id)
    full = commission.split(leg.leg_price, leg.booking.commission_rate)
    assert float(rows["relay"].net_amount) == 10
    assert rows["relay"].net_amount + rows["trip"].net_amount == full.net, "iki pay toplamı işin kazancı"
    assert rows["trip"].commission_amount == full.commission
    assert str(rows["trip"].driver_id) == second_id


# --- 40 işi bırakma -----------------------------------------------------------------------


def test_driver_releases_job_more_than_24h_before(client, db, ops):
    driver, customer, code, leg_id = _accepted(client, ops)
    r = client.post(f"{API}/driver/trips/{leg_id}/release", headers=driver, json={"reason": "vehicle"})
    assert r.status_code == 200 and r.json()["released"] is True, r.text
    leg = _leg(db, leg_id)
    assert leg.driver_id is None and leg.status is LegStatus.PENDING
    assert _job(client, driver, code) is None, "bıraktığı iş havuzunda yeniden görünmez"
    other, _ = onboard_driver(client, ops, online=False)
    assert _job(client, other, code) is not None


def test_release_within_24h_becomes_staff_request(client, db, ops):
    driver, customer, code, leg_id = _accepted(client, ops)
    make_due(db, leg_id, 60 * 20)
    r = client.post(f"{API}/driver/trips/{leg_id}/release", headers=driver, json={"reason": "health"})
    assert r.status_code == 200 and r.json()["released"] is False
    assert _leg(db, leg_id).driver_id is not None
    issue = next(i for i in client.get(f"{API}/admin/trip-issues", headers=ops).json() if i["leg_id"] == leg_id)
    assert issue["kind"] == "release_request" and len(_alarms(db, "driver_issue", leg_id)) == 1
    r = client.post(f"{API}/driver/trips/{leg_id}/release", headers=driver, json={"reason": "health"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "issue_already_open"
    r = client.post(f"{API}/admin/trip-issues/{issue['id']}/resolve", headers=ops, json={"action": "release_to_pool"})
    assert r.status_code == 200, r.text
    assert _leg(db, leg_id).status is LegStatus.PENDING
    assert "job_reassigned" in _updates(client, driver, "driver")


def test_release_after_departure_is_rejected(client, db, ops):
    driver, _, _, leg_id = _accepted(client, ops)
    make_due(db, leg_id, 60)
    _event(client, driver, leg_id, "yola_cikti")
    r = client.post(f"{API}/driver/trips/{leg_id}/release", headers=driver, json={"reason": "other"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "trip_started"


# --- 61 yeni iş ---------------------------------------------------------------------------


def _job_notices(client, driver, code):
    return [u for u in client.get(f"{API}/driver/updates", headers=driver).json()
            if u["code"] == "new_job" and u["data"]["booking_code"] == code]


def test_new_scheduled_job_notifies_only_eligible_drivers(client, db, ops, monkeypatch):
    from app.services import ops_watch

    monkeypatch.setattr(ops_watch, "is_quiet", lambda now: False)
    fits, _ = onboard_driver(client, ops, online=False)
    other, _ = onboard_driver(client, ops, vehicle_type="vip_van", online=False)
    _, code = _paid_booking(client)
    _watch(db)
    _watch(db)
    assert len(_job_notices(client, fits, code)) == 1
    assert not _job_notices(client, other, code)


def test_new_job_waits_until_morning_unless_urgent(client, db, ops, monkeypatch):
    from app.services import ops_watch

    monkeypatch.setattr(ops_watch, "is_quiet", lambda now: True)
    fits, _ = onboard_driver(client, ops, online=False)
    _, later = _paid_booking(client, hours_ahead=72)
    _, urgent = _paid_booking(client, hours_ahead=8)
    _watch(db)
    assert not _job_notices(client, fits, later)
    assert len(_job_notices(client, fits, urgent)) == 1
    monkeypatch.setattr(ops_watch, "is_quiet", lambda now: False)
    _watch(db)
    assert len(_job_notices(client, fits, later)) == 1


def test_quiet_hours_are_local_23_to_07():
    from app.services import ops_watch

    at = lambda h, m=0: datetime(2026, 12, 25, h, m, tzinfo=timezone.utc)  # noqa: E731 - TR = UTC+3
    assert ops_watch.is_quiet(at(20)) and ops_watch.is_quiet(at(3, 59))
    assert not ops_watch.is_quiet(at(4)) and not ops_watch.is_quiet(at(19, 59))


# --- 38 şoför bulunamadı --------------------------------------------------------------------


def test_unassigned_job_alarms_at_12_and_3_hours_without_customer_message(client, db, ops):
    customer, code = _paid_booking(client)
    leg_id = client.get(f"{API}/me/bookings/{code}", headers=customer).json()["legs"][0]["id"]
    make_due(db, leg_id, 60 * 11)
    _watch(db)
    _watch(db)
    assert len(_alarms(db, "leg_unassigned_early", leg_id)) == 1
    assert _updates(client, customer) == []


# --- 49 bitirilmeyen yolculuk ---------------------------------------------------------------


@pytest.mark.usefixtures("relaxed_trip_clock")
def test_unfinished_trip_reminds_driver_then_alarms_staff(client, db, ops):
    from tests.trip_clock import backdate_start

    driver, _, _, leg_id = _accepted(client, ops)
    for e in ("yola_cikti", "vardi", "basladi"):
        _event(client, driver, leg_id, e)
    planned = _leg(db, leg_id).duration_minutes or 60
    _watch(db)
    assert "finish_reminder" not in _updates(client, driver, "driver")
    backdate_start(db, leg_id, planned + 31)
    _watch(db)
    _watch(db)
    assert _updates(client, driver, "driver").count("finish_reminder") == 1
    assert not _alarms(db, "trip_not_finished", leg_id)
    backdate_start(db, leg_id, 95)
    _watch(db)
    _watch(db)
    assert len(_alarms(db, "trip_not_finished", leg_id)) == 1
    assert _leg(db, leg_id).status is LegStatus.STARTED, "otomatik kapatılmaz"


# --- 31 rötar çakışması ---------------------------------------------------------------------


def test_big_delay_clashing_with_next_job_warns_driver_and_staff(client, db, ops):
    driver, _, _, first_leg = _accepted(client, ops)
    customer2, code2 = _paid_booking(client, hours_ahead=80)
    job = _job(client, driver, code2)
    second_leg = client.post(f"{API}/driver/jobs/{job['leg_id']}/accept", headers=driver).json()["leg_id"]
    from app.models import FlightInfo
    from app.models.enums import FlightDirection

    a, b = _leg(db, first_leg), _leg(db, second_leg)
    a.pickup_at, b.pickup_at = _now() + timedelta(hours=1), _now() + timedelta(hours=5)
    db.add(FlightInfo(booking_leg_id=a.id, flight_no="TK1", direction=FlightDirection.ARRIVAL, status="gecikmeli",
                      provider_scheduled_at=a.pickup_at, estimated_at=a.pickup_at,
                      purge_at=_now() + timedelta(days=2)))
    db.commit()
    _watch(db)
    assert "job_clash" not in _updates(client, driver, "driver")
    _leg(db, first_leg).flight.estimated_at = _now() + timedelta(hours=4)
    db.commit()
    _watch(db)
    _watch(db)
    assert _updates(client, driver, "driver").count("job_clash") == 1
    assert len(_alarms(db, "driver_job_clash", second_leg)) == 1


# --- 46 araç belgesi ------------------------------------------------------------------------


def test_expired_vehicle_document_releases_its_jobs(client, db, ops):
    from app.localtime import local_date
    from app.services import jobs

    driver, customer, code, leg_id = _accepted(client, ops)
    vehicle_id = _leg(db, leg_id).vehicle_id
    doc = db.scalar(select(Document).where(Document.owner_type == DocumentOwner.VEHICLE,
                                           Document.owner_id == vehicle_id).limit(1))
    doc.valid_until = local_date(_now()) + timedelta(days=7)
    db.commit()
    jobs.warn_expiring_documents(db, _now())
    db.commit()
    jobs.warn_expiring_documents(db, _now())
    db.commit()
    assert _updates(client, driver, "driver").count("document_expiring") == 1

    doc.valid_until = local_date(_now()) - timedelta(days=1)
    db.commit()
    jobs.expire_documents(db, _now())
    db.commit()
    assert db.get(Vehicle, vehicle_id).status is VehicleStatus.PASSIVE
    leg = _leg(db, leg_id)
    assert leg.driver_id is None and leg.status is LegStatus.PENDING
    assert "job_reassigned" in _updates(client, driver, "driver")
    assert len(_alarms(db, "vehicle_expired_jobs_released", vehicle_id)) == 1


def test_issue_note_is_encrypted_and_driver_must_own_trip(client, db, ops):
    driver, _, _, leg_id = _accepted(client, ops)
    stranger, _ = onboard_driver(client, ops, online=False)
    assert client.post(f"{API}/driver/trips/{leg_id}/issues", headers=stranger,
                       json={"kind": "breakdown"}).status_code == 404
    client.post(f"{API}/driver/trips/{leg_id}/issues", headers=driver, json={"kind": "other", "note": "gizli not"})
    from sqlalchemy import text

    raw = db.execute(text("select note from trip_issues where booking_leg_id = :l"), {"l": leg_id}).scalar()
    assert "gizli" not in raw
    assert db.scalar(select(TripIssue).where(TripIssue.booking_leg_id == uuid.UUID(leg_id))).note == "gizli not"
    assert db.scalar(select(TripUpdate.id).limit(1)) is not None


def test_issue_note_and_location_are_erased_after_30_days(client, db, ops):
    driver, _, _, leg_id = _accepted(client, ops)
    client.post(f"{API}/driver/trips/{leg_id}/issues", headers=driver,
                json={"kind": "delay", "note": "Trafik, Otel Deniz önü", "lat": 36.8, "lng": 30.7})
    issue = db.scalar(select(TripIssue).where(TripIssue.booking_leg_id == uuid.UUID(leg_id)))
    jobs.purge_trip_messages(db, _leg(db, leg_id).pickup_at + timedelta(days=31))
    db.commit()
    db.refresh(issue)
    assert issue.note is None and issue.latitude is None and issue.kind == "delay"


def test_replacement_form_is_closed_before_departure(client, ops):
    _, _, _, leg_id = _accepted(client, ops)
    r = client.get(f"{API}/admin/dispatch/legs/{leg_id}/replacement", headers=ops)
    assert r.status_code == 409 and r.json()["error"]["code"] == "leg_not_replaceable"


def test_relay_location_is_erased_after_30_days(client, db, ops):
    _, _, _, leg_id = _accepted(client, ops)
    leg = _leg(db, leg_id)
    leg.relay_lat, leg.relay_lng, leg.relay_at = 36.75, 30.6, leg.pickup_at
    db.commit()
    jobs.purge_trip_messages(db, leg.pickup_at + timedelta(days=31))
    db.commit()
    leg = _leg(db, leg_id)
    assert leg.relay_lat is None and leg.relay_lng is None and leg.relay_at is not None
