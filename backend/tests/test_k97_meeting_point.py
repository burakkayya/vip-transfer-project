"""K-97: havalimanı buluşma noktası. Nokta panelde kontrol edilmedi başlar; onaylanınca müşteri ve sürücü görür."""

import pytest
from sqlalchemy import select

from app.models import MeetingGuide, Region
from app.models.enums import RegionType
from tests.test_api_driver_admin import ops  # noqa: F401 - fikstür
from tests.test_meeting import _codes, _setup
from tests.trip_clock import relaxed_trip_clock  # noqa: F401 - fikstür

API = "/api/v1"
pytestmark = pytest.mark.usefixtures("relaxed_trip_clock")
POINT = {"lat": "36.915199", "lng": "30.803195", "label": {"tr": "Çıkış kapısının önü", "en": "Outside the exit"}}


def _ayt(client, headers):
    return [g for g in client.get(f"{API}/admin/meeting-guides", headers=headers).json() if g["region"] == "Antalya Havalimanı"]


def _body(guide, **extra):
    return {"region_id": guide["region_id"], "terminal": guide["terminal"], "is_active": guide["is_active"],
            "steps": [{"texts": s["texts"]} for s in guide["steps"]], **extra}


@pytest.fixture
def restore(db):
    """Rehber satırları testler arasında paylaşılır; değişiklik geri alınır."""
    fields = ("is_active", "point_lat", "point_lng", "point_label", "driver_note", "point_checked_at", "steps", "terminal")
    before = {g.id: {f: getattr(g, f) for f in fields} for g in db.scalars(select(MeetingGuide))}
    yield
    db.expire_all()
    for g in db.scalars(select(MeetingGuide)):
        for f, v in before.get(g.id, {}).items():
            setattr(g, f, v)
    db.commit()


def test_seed_prepares_every_airport_unchecked(db):
    airports = list(db.scalars(select(Region).where(Region.type == RegionType.AIRPORT, Region.iata_code.in_(
        ["AYT", "GZP", "DLM", "BJV", "IST", "SAW", "ESB", "ADB", "NAV", "ASR"]))))
    assert len(airports) == 10
    for region in airports:
        points = [g for g in db.scalars(select(MeetingGuide).where(MeetingGuide.region_id == region.id))
                  if g.point_lat is not None]
        assert points, region.iata_code
        for g in points:
            assert g.point_checked_at is None
            assert len(g.point_label) == 12 and all(g.point_label.values())
            assert abs(g.point_lat - region.latitude) < 1 and abs(g.point_lng - region.longitude) < 1
            # Terminale özel kayıt, nokta onaylanana kadar müşteriye sekme olarak da görünmez.
            assert g.terminal == "" or g.is_active is False


def test_unchecked_point_is_hidden_and_checked_point_is_shown(client, ops, restore):
    driver, customer, code, _job, trip = _setup(client, ops)
    guide = next(g for g in _ayt(client, ops) if g["terminal"] == "")
    url = f"{API}/admin/meeting-guides/{guide['id']}"

    def seen():
        data = client.get(f"{API}/me/bookings/{code}/meeting-guide", headers=customer, params={"lang": "en"}).json()
        return next(g for g in data["guides"] if g["id"] == guide["id"])["point"]

    def driver_sees():
        r = client.get(f"{API}/driver/trips/{trip['leg_id']}/meeting-points", headers=driver)
        assert r.status_code == 200, r.text
        return r.json()

    r = client.put(url, headers=ops, json=_body(guide, point=POINT, driver_note="Kısa süreli park", point_checked=False))
    assert r.status_code == 200 and r.json()["point_checked_at"] is None and r.json()["point"]["lat"] == "36.915199"
    assert seen() is None and driver_sees() == []

    r = client.put(url, headers=ops, json=_body(guide, point=POINT, driver_note="Kısa süreli park", point_checked=True))
    assert r.json()["point_checked_at"]
    assert seen() == {"lat": "36.915199", "lng": "30.803195", "label": "Outside the exit"}
    assert driver_sees() == [{"terminal": "", "lat": "36.915199", "lng": "30.803195", "label": "Çıkış kapısının önü",
                              "note": "Kısa süreli park"}]
    # Eski panel gövdesi (nokta alanları yok) noktayı silmez.
    assert client.put(url, headers=ops, json=_body(guide)).json()["point_checked_at"]
    assert seen() is not None
    # Nokta silinince onay da kalkar.
    r = client.put(url, headers=ops, json=_body(guide, point=None, point_checked=True))
    assert r.json()["point"] is None and r.json()["point_checked_at"] is None
    assert seen() is None


def test_point_needs_label_and_turkish_coordinates(client, ops, restore):
    guide = next(g for g in _ayt(client, ops) if g["terminal"] == "")
    url = f"{API}/admin/meeting-guides/{guide['id']}"
    for bad in ({**POINT, "label": {}}, {**POINT, "lat": "95"}, {**POINT, "label": {"xx": "a"}}):
        assert client.put(url, headers=ops, json=_body(guide, point=bad)).status_code == 422
    far = client.put(url, headers=ops, json=_body(guide, point={**POINT, "lat": "41.0", "lng": "29.0"}))
    assert far.json()["error"]["code"] == "guide_point_far"


def test_moved_point_must_be_checked_again(client, ops, restore):
    guide = next(g for g in _ayt(client, ops) if g["terminal"] == "")
    url = f"{API}/admin/meeting-guides/{guide['id']}"
    first = client.put(url, headers=ops, json=_body(guide, point=POINT, point_checked=True)).json()["point_checked_at"]
    assert first
    r = client.put(url, headers=ops, json=_body(guide, point={**POINT, "lat": "36.9153"}, point_checked=False))
    assert r.json()["point_checked_at"] is None


def test_driver_only_sees_points_of_own_airport_trip(client, ops):
    _driver, _customer, _code, _job, trip = _setup(client, ops)
    other, *_ = _setup(client, ops)
    assert client.get(f"{API}/driver/trips/{trip['leg_id']}/meeting-points", headers=other).status_code == 404


def test_at_meeting_point_reaches_driver_once(client, ops):
    driver, customer, code, _job, trip = _setup(client, ops)
    url = f"{API}/me/bookings/{code}/passenger-status"
    for _ in range(2):
        r = client.post(url, headers=customer, json={"status": "noktada"})
        assert r.status_code == 200 and r.json()["passenger_status"] == "noktada"
    assert _codes(client, driver, "driver").count("passenger_at_point") == 1
    # Durum geri gitmez.
    assert client.post(url, headers=customer, json={"status": "bagajda"}).json()["passenger_status"] == "noktada"
    assert client.get(f"{API}/driver/trips/{trip['leg_id']}", headers=driver).json()["passenger_status"] == "noktada"
