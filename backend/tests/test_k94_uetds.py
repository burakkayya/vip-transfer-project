"""K-94: U-ETDS bildirimi için rezervasyon ön süresi 2 saat ve ilgili ayarlar; rezervasyonda yolcu kimlikleri
(U-ETDS yolcu listesi), şifreli saklama ve süreli silme."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select, text

from app.errors import DomainError, ServiceUnavailable
from app.models import Booking, BookingPassenger, SystemSetting
from app.providers import uetds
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
        status = None

        def __init__(self, at):
            self.pickup_at = at

    class _B:
        legs = [_Leg(now), _Leg(now + timedelta(days=5))]
        cancelled_at = None

    assert passengers.purge_at_for(_B(), now) == now + timedelta(days=5, hours=24)
    _B.cancelled_at = now + timedelta(hours=1)
    assert passengers.purge_at_for(_B(), now) == now + timedelta(hours=25)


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
    assert b["passengers"][0]["gender"] in ("E", "K")
    assert "C01X000T47" not in r.content.decode()

    client.post(f"{API}/me/bookings/{code}/cancel", headers=headers, json={"reason": "x"})
    db.expire_all()
    c = db.get(Customer, c.id)
    privacy.anonymize_customer(db, c, datetime.now(timezone.utc))
    db.commit()
    assert _passenger_rows(db, code) == 0


# --- U-ETDS sağlayıcısı (Görev 3) ---------------------------------------------

_PW = "cok-gizli-uetds-parolasi"


def _trip(**over) -> uetds.UetdsTrip:
    base = {
        "departure_at": datetime(2026, 12, 20, 7, 30, tzinfo=timezone.utc),
        "from_place": "İstanbul Havalimanı", "to_place": "Sultanahmet, Fatih", "plate": "34ABC123",
        "driver_first_name": "Ali", "driver_last_name": "Yılmaz", "driver_tc": "10000000146",
        "passengers": [passengers.PassengerInput("Anna", "Schmidt", "DE", "K", "C01X000T47"),
                       passengers.PassengerInput("Mehmet", "Kaya", "TR", "E", "10000000146")],
        "ref": "leg-1",
    }
    return uetds.UetdsTrip(**{**base, **over})


def test_fake_provider_roundtrip():
    fake = uetds.reset_fake_uetds()
    trip = _trip()
    ref = fake.create(trip)
    assert ref and fake.trips[ref] == trip
    moved = _trip(plate="34XYZ987")
    fake.update(ref, moved)
    fake.cancel(ref, "müşteri iptal etti")
    assert [c[0] for c in fake.calls] == ["create", "update", "cancel"]
    assert fake.trips[ref] == moved and fake.cancelled[ref] == "müşteri iptal etti"

    fake.fail_next = ServiceUnavailable("U-ETDS yanıt vermedi")
    with pytest.raises(ServiceUnavailable):
        fake.create(trip)
    assert fake.fail_next is None  # tek seferlik
    assert fake.create(trip) != ref


def test_get_uetds_provider_by_setting(monkeypatch):
    from app.config import get_settings
    s = get_settings()
    monkeypatch.setattr(s, "uetds_provider", "off")
    assert uetds.get_uetds_provider() is None
    monkeypatch.setattr(s, "uetds_provider", "fake")
    fake = uetds.reset_fake_uetds()
    assert uetds.get_uetds_provider() is fake
    monkeypatch.setattr(s, "uetds_provider", "soap")
    monkeypatch.setattr(s, "uetds_username", "kurum")
    monkeypatch.setattr(s, "uetds_password", SecretStr(_PW))
    monkeypatch.setattr(s, "uetds_endpoint", "https://uetds.example.test/arizi")
    assert isinstance(uetds.get_uetds_provider(), uetds.SoapUetdsProvider)
    monkeypatch.setattr(s, "uetds_password", SecretStr(""))
    with pytest.raises(RuntimeError):
        uetds.get_uetds_provider()


def test_uetds_soap_requires_credentials_in_prod(tmp_path):
    from pydantic import ValidationError

    from tests.test_security_config import _prod

    sa = tmp_path / "sa.json"
    sa.write_text("{}", encoding="utf-8")
    assert _prod(str(sa)).uetds_provider == "off"
    with pytest.raises(ValidationError, match="GETAWAY_UETDS"):
        _prod(str(sa), uetds_provider="soap", uetds_endpoint="https://u.example.test")
    with pytest.raises(ValidationError, match="https"):
        _prod(str(sa), uetds_provider="soap", uetds_username="kurum", uetds_password=_PW,
              uetds_endpoint="http://u.example.test")
    with pytest.raises(ValidationError, match="sahte U-ETDS"):
        _prod(str(sa), uetds_provider="fake")
    s = _prod(str(sa), uetds_provider="soap", uetds_username="kurum", uetds_password=_PW,
              uetds_endpoint="https://u.example.test")
    assert _PW not in repr(s)


def _soap_ok(op: str, ref: str = "998877") -> str:
    return (f'<?xml version="1.0"?><S:Envelope xmlns:S="http://schemas.xmlsoap.org/soap/envelope/"><S:Body>'
            f'<ns2:{op}Response xmlns:ns2="{uetds.SOAP_NS}"><return><sonucKodu>0</sonucKodu>'
            f'<sonucMesaji>İşlem başarılı</sonucMesaji><uetdsSeferReferansNo>{ref}</uetdsSeferReferansNo>'
            f'</return></ns2:{op}Response></S:Body></S:Envelope>')


def _soap_err(op: str, msg: str) -> str:
    return (f'<S:Envelope xmlns:S="http://schemas.xmlsoap.org/soap/envelope/"><S:Body>'
            f'<ns2:{op}Response xmlns:ns2="{uetds.SOAP_NS}"><return><sonucKodu>12</sonucKodu>'
            f'<sonucMesaji>{msg}</sonucMesaji></return></ns2:{op}Response></S:Body></S:Envelope>')


def _soap(handler) -> uetds.SoapUetdsProvider:
    return uetds.SoapUetdsProvider(endpoint="https://uetds.example.test/arizi", username="kurum",
                                   password=_PW, transport=httpx.MockTransport(handler))


def _op(request: httpx.Request) -> str:
    return request.headers["SOAPAction"].strip('"')


def test_soap_envelope_contains_passengers(caplog):
    prov = _soap(lambda r: httpx.Response(200, text=_soap_ok(_op(r))))
    p = _trip().passengers[0]
    env = prov._envelope(uetds.OP_ADD_PASSENGER, prov._passenger_params("998877", p))
    assert "C01X000T47" in env and ">DE<" in env and "Schmidt" in env and "998877" in env
    assert _PW not in env and "kurum" not in env

    sent: list[httpx.Request] = []

    def ok(request):
        sent.append(request)
        return httpx.Response(200, text=_soap_ok(_op(request)))

    caplog.set_level(logging.DEBUG)
    prov = _soap(ok)
    assert prov.create(_trip()) == "998877"
    ops = [_op(r) for r in sent]
    assert ops == [uetds.OP_ADD_TRIP, uetds.OP_ADD_STAFF, uetds.OP_ADD_PASSENGER, uetds.OP_ADD_PASSENGER]
    body = sent[0].content.decode()
    assert "34ABC123" in body and "2026-12-20" in body and "10:30" in body  # İstanbul saati
    assert _PW in body  # kimlik bilgisi yalnızca giden istekte
    logs = caplog.text
    assert _PW not in logs and "C01X000T47" not in logs and "10000000146" not in logs

    sent.clear()
    prov.update("998877", _trip(plate="34XYZ987"))
    prov.cancel("998877", "müşteri iptal etti")
    assert [_op(r) for r in sent] == [uetds.OP_UPDATE_TRIP, uetds.OP_CANCEL_TRIP]
    assert "34XYZ987" in sent[0].content.decode() and "müşteri iptal etti" in sent[1].content.decode()


def test_soap_error_mapping(caplog):
    caplog.set_level(logging.DEBUG)
    rejected = _soap(lambda r: httpx.Response(200, text=_soap_err(_op(r), "C01X000T47 nolu yolcu hatalı plaka")))
    with pytest.raises(uetds.UetdsRejected) as exc:
        rejected.cancel("998877", "x")
    assert "hatalı plaka" in exc.value.message
    assert isinstance(exc.value, DomainError) and not isinstance(exc.value, ServiceUnavailable)

    # Yolcu eklenemezse açılan sefer geri alınır (yeniden denemede çift sefer kalmasın), hata korunur.
    sent: list[str] = []

    def passenger_fails(request):
        sent.append(_op(request))
        if _op(request) == uetds.OP_ADD_PASSENGER:
            return httpx.Response(200, text=_soap_err(uetds.OP_ADD_PASSENGER, "C01X000T47 kimlik no geçersiz"))
        return httpx.Response(200, text=_soap_ok(_op(request)))

    with pytest.raises(uetds.UetdsRejected) as exc:
        _soap(passenger_fails).create(_trip())
    assert "C01X000T47" not in exc.value.message  # kimlik no iletiden ayıklanır
    assert sent[-1] == uetds.OP_CANCEL_TRIP

    for handler in (lambda r: httpx.Response(503, text="bakım"),
                    lambda r: httpx.Response(500, text="<S:Envelope/>"),
                    lambda r: httpx.Response(200, text="html değil xml"),
                    lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("zaman aşımı", request=r))):
        with pytest.raises(ServiceUnavailable):
            _soap(handler).cancel("998877", "x")
    assert _PW not in caplog.text
    assert uetds.TIMEOUT_SECONDS == 15


def _fault(code: str, text: str) -> str:
    return ('<S:Envelope xmlns:S="http://schemas.xmlsoap.org/soap/envelope/"><S:Body><S:Fault>'
            f'<faultcode>S:{code}</faultcode><faultstring>{text}</faultstring></S:Fault></S:Body></S:Envelope>')


def test_soap_faults_and_4xx_classified():
    # Şema/doğrulama hatası: JAX-WS HTTP 500 + Client Fault döner; veri hatasıdır, kalıcı.
    client_fault = _soap(lambda r: httpx.Response(500, text=_fault("Client", "aracPlaka alanı zorunludur")))
    with pytest.raises(uetds.UetdsRejected) as exc:
        client_fault.cancel("998877", "x")
    assert "aracPlaka alanı zorunludur" in exc.value.message
    # HTTP 200 ile gelen Client Fault da aynı; kimlik no iletide maskelenir.
    sent: list[str] = []

    def fault_on_passenger(request):
        sent.append(_op(request))
        if _op(request) == uetds.OP_ADD_PASSENGER:
            return httpx.Response(200, text=_fault("Client", "C01X000T47 geçersiz"))
        return httpx.Response(200, text=_soap_ok(_op(request)))

    with pytest.raises(uetds.UetdsRejected) as exc:
        _soap(fault_on_passenger).create(_trip())
    assert "C01X000T47" not in exc.value.message and sent[-1] == uetds.OP_CANCEL_TRIP
    # Sunucu kaynaklı Fault geçicidir.
    with pytest.raises(ServiceUnavailable):
        _soap(lambda r: httpx.Response(500, text=_fault("Server", "iç hata"))).cancel("998877", "x")

    for status in (401, 403, 400):
        with pytest.raises(uetds.UetdsRejected) as exc:
            _soap(lambda r, s=status: httpx.Response(s, text="yetkisiz")).cancel("998877", "x")
        assert f"HTTP {status}" in exc.value.message and not isinstance(exc.value, ServiceUnavailable)
        assert ("yetki hatası" in exc.value.message) == (status != 400)
    for status in (408, 429):
        with pytest.raises(ServiceUnavailable):
            _soap(lambda r, s=status: httpx.Response(s, text="")).cancel("998877", "x")


def test_soap_unexpected_error_still_rolls_back_trip():
    sent: list[str] = []

    def boom(request):
        sent.append(_op(request))
        if _op(request) == uetds.OP_ADD_STAFF:
            raise RuntimeError("beklenmeyen")
        return httpx.Response(200, text=_soap_ok(_op(request)))

    with pytest.raises(RuntimeError):
        _soap(boom).create(_trip())
    assert sent == [uetds.OP_ADD_TRIP, uetds.OP_ADD_STAFF, uetds.OP_CANCEL_TRIP]


def test_soap_envelope_escapes_xml():
    p = passengers.PassengerInput("Seán", "O'Brien & <Co>", "IE", "E", "P1234567")
    env = uetds.SoapUetdsProvider._envelope(uetds.OP_ADD_PASSENGER, uetds.SoapUetdsProvider._passenger_params("1", p))
    assert "O'Brien &amp; &lt;Co&gt;" in env and "<Co>" not in env
    import xml.etree.ElementTree as ET
    assert any((el.text or "") == "O'Brien & <Co>" for el in ET.fromstring(env).iter())


# --- Otomatik bildirim ve atanmamış iş alarmı (Görev 4) ------------------------

from app.models import BookingLeg, Driver, UetdsSubmission  # noqa: E402
from app.models.enums import LegStatus  # noqa: E402
from app.services import uetds as uetds_service  # noqa: E402
from tests.conftest import pay  # noqa: E402
from tests.test_api_driver_admin import onboard_driver, ops  # noqa: E402, F401 - fikstür

VALID_TC = "10000000146"


@pytest.fixture
def fake_uetds(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "uetds_provider", "fake")
    return uetds.reset_fake_uetds()


@pytest.fixture
def alarms(monkeypatch):
    from app.services import incidents

    seen: list[dict] = []

    def record(code, title, **kw):
        seen.append({"code": code, "title": title, **kw})

    monkeypatch.setattr(incidents, "alarm", record)
    return seen


def _booking(db, code) -> Booking:
    db.expire_all()
    return db.scalar(select(Booking).where(Booking.booking_code == code))


def _driver(client, db, ops, *, tc: str | None = VALID_TC) -> str:
    _, driver_id = onboard_driver(client, ops, online=False)
    d = db.get(Driver, uuid.UUID(driver_id))
    d.national_id = tc
    d.full_name = "Ali Rıza Yılmaz"
    db.commit()
    return driver_id


def _paid(client, db, **body) -> tuple[dict, str]:
    customer = otp_login(client, random_phone())
    r = client.post(f"{API}/me/bookings", headers=customer, json=booking_body(client, **body))
    assert r.status_code == 201, r.text
    code = r.json()["booking_code"]
    pay(client, customer, code)
    return customer, code


def _assigned(client, db, ops, driver_id: str) -> tuple[dict, str, BookingLeg]:
    customer, code = _paid(client, db)
    leg_id = _booking(db, code).legs[0].id
    r = client.post(f"{API}/admin/dispatch/legs/{leg_id}/assign", headers=ops, json={"driver_id": driver_id})
    assert r.status_code == 204, r.text
    db.expire_all()
    return customer, code, db.get(BookingLeg, leg_id)


def _leg_ops(fake, leg_id) -> list[str]:
    refs = {ref for op, ref, x in fake.calls if op != "cancel" and x.ref == str(leg_id)}
    return [op for op, ref, x in fake.calls if (op != "cancel" and x.ref == str(leg_id)) or (op == "cancel" and ref in refs)]


def _sub(db, leg_id) -> UetdsSubmission | None:
    db.expire_all()
    return db.scalar(select(UetdsSubmission).where(UetdsSubmission.booking_leg_id == leg_id))


def _mine(alarms, booking_id, code=None) -> list[dict]:
    return [a for a in alarms if a.get("booking_id") == booking_id and (code is None or a["code"] == code)]


def test_submits_at_120_minutes(client, db, ops, fake_uetds, alarms):
    driver_id = _driver(client, db, ops)
    _, code, leg = _assigned(client, db, ops, driver_id)
    assert jobs.submit_uetds in jobs.ALL_JOBS
    jobs.submit_uetds(db, leg.pickup_at - timedelta(minutes=121))
    assert _leg_ops(fake_uetds, leg.id) == [] and _sub(db, leg.id) is None

    now = leg.pickup_at - timedelta(minutes=119)
    assert jobs.submit_uetds(db, now) >= 1
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    assert _leg_ops(fake_uetds, leg.id) == ["create"]
    sub = _sub(db, leg.id)
    assert sub.status == "gonderildi" and sub.trip_ref and sub.attempts == 0 and sub.submitted_at == now
    assert str(sub.driver_id) == driver_id and sub.vehicle_id == leg.vehicle_id
    trip = fake_uetds.trips[sub.trip_ref]
    assert (trip.driver_first_name, trip.driver_last_name, trip.driver_tc) == ("Ali Rıza", "Yılmaz", VALID_TC)
    assert trip.departure_at == leg.pickup_at and trip.plate == leg.vehicle.plate
    assert [p.last_name for p in trip.passengers] == ["Schmidt0", "Schmidt1"]
    assert uetds_service.leg_status(db, leg) == "gonderildi"
    assert _mine(alarms, leg.booking_id) == []


def test_unassigned_leg_not_submitted_but_alarms_at_3h(client, db, fake_uetds, alarms):
    _, code = _paid(client, db)
    leg = _booking(db, code).legs[0]
    assert jobs.alarm_unassigned_legs in jobs.ALL_JOBS
    jobs.alarm_unassigned_legs(db, leg.pickup_at - timedelta(hours=3, minutes=1))
    assert _mine(alarms, leg.booking_id) == []

    now = leg.pickup_at - timedelta(hours=3) + timedelta(minutes=1)
    jobs.alarm_unassigned_legs(db, now)
    jobs.alarm_unassigned_legs(db, now + timedelta(minutes=1))
    mine = _mine(alarms, leg.booking_id)
    assert len(mine) == 1 and mine[0]["code"] == "leg_unassigned" and mine[0]["level"] == "error"
    assert mine[0]["kind"] == "provider"
    db.expire_all()
    assert db.get(BookingLeg, leg.id).unassigned_alarm_at == now

    jobs.submit_uetds(db, leg.pickup_at - timedelta(minutes=119))
    assert _leg_ops(fake_uetds, leg.id) == [] and _sub(db, leg.id) is None
    assert uetds_service.leg_status(db, db.get(BookingLeg, leg.id)) == "atanmamis"
    # Açık bırakılan atanmamış iş sürücü iş havuzunu (POOL_LIMIT) doldurup sonraki dosyaların işlerini gizlemesin.
    db.get(BookingLeg, leg.id).status = LegStatus.CANCELLED
    db.commit()


def test_reassignment_updates_existing_submission(client, db, ops, fake_uetds, alarms):
    first = _driver(client, db, ops)
    second = _driver(client, db, ops)
    _, code, leg = _assigned(client, db, ops, first)
    now = leg.pickup_at - timedelta(minutes=110)
    jobs.submit_uetds(db, now)
    ref = _sub(db, leg.id).trip_ref

    # Yalnızca araç değişti: mevcut sefer güncellenir.
    from app.models import DriverVehicleAssignment

    other_vehicle = leg.vehicle_id
    second_vehicle = db.scalar(select(DriverVehicleAssignment.vehicle_id)
                               .where(DriverVehicleAssignment.driver_id == uuid.UUID(second)))
    leg_row = db.get(BookingLeg, leg.id)
    leg_row.vehicle_id = second_vehicle
    db.commit()
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    assert _leg_ops(fake_uetds, leg.id) == ["create", "update"]
    sub = _sub(db, leg.id)
    assert sub.trip_ref == ref and sub.vehicle_id == second_vehicle != other_vehicle and sub.status == "gonderildi"
    jobs.submit_uetds(db, now + timedelta(minutes=2))
    assert _leg_ops(fake_uetds, leg.id) == ["create", "update"]

    # Sürücü değişti: eski sefer iptal edilir, yenisi açılır.
    leg_row = db.get(BookingLeg, leg.id)
    leg_row.driver_id = uuid.UUID(second)
    db.commit()
    jobs.submit_uetds(db, now + timedelta(minutes=3))
    assert _leg_ops(fake_uetds, leg.id) == ["create", "update", "cancel", "create"]
    sub = _sub(db, leg.id)
    assert sub.trip_ref != ref and str(sub.driver_id) == second and sub.status == "gonderildi"
    assert ref in fake_uetds.cancelled


def test_cancel_after_submit_cancels_trip(client, db, ops, fake_uetds, alarms):
    driver_id = _driver(client, db, ops)
    customer, code, leg = _assigned(client, db, ops, driver_id)
    now = leg.pickup_at - timedelta(minutes=100)
    jobs.submit_uetds(db, now)
    ref = _sub(db, leg.id).trip_ref
    r = client.post(f"{API}/me/bookings/{code}/cancel", headers=customer, json={"reason": "plan değişti"})
    assert r.status_code == 200, r.text
    sub = _sub(db, leg.id)
    assert sub.status == "gonderildi" and sub.next_attempt_at is not None  # iptal kuyruğunda
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    jobs.submit_uetds(db, now + timedelta(minutes=2))
    assert _leg_ops(fake_uetds, leg.id) == ["create", "cancel"] and ref in fake_uetds.cancelled
    sub = _sub(db, leg.id)
    assert sub.status == "iptal" and sub.next_attempt_at is None
    assert uetds_service.leg_status(db, db.get(BookingLeg, leg.id)) == "iptal"


def test_provider_error_retries_and_alarms_once(client, db, ops, fake_uetds, alarms):
    driver_id = _driver(client, db, ops)
    _, code, leg = _assigned(client, db, ops, driver_id)
    now = leg.pickup_at - timedelta(minutes=115)
    fake_uetds.fail_next = ServiceUnavailable("U-ETDS yanıt vermedi")
    jobs.submit_uetds(db, now)
    sub = _sub(db, leg.id)
    assert sub.status == "hata" and sub.attempts == 1 and sub.trip_ref is None
    assert sub.next_attempt_at == now + timedelta(minutes=5) and sub.last_error
    assert uetds_service.leg_status(db, db.get(BookingLeg, leg.id)) == "hata"

    fake_uetds.fail_next = ServiceUnavailable("U-ETDS yanıt vermedi")
    jobs.submit_uetds(db, now + timedelta(minutes=4))  # 5 dk dolmadı: denenmez
    assert fake_uetds.fail_next is not None and _sub(db, leg.id).attempts == 1
    jobs.submit_uetds(db, now + timedelta(minutes=6))  # dener, yine hata
    assert fake_uetds.fail_next is None and _sub(db, leg.id).attempts == 2
    jobs.submit_uetds(db, now + timedelta(minutes=12))  # başarır
    sub = _sub(db, leg.id)
    assert sub.status == "gonderildi" and sub.attempts == 0 and sub.last_error is None and sub.trip_ref
    mine = _mine(alarms, leg.booking_id, "uetds_submit_failed")
    assert len(mine) == 1 and mine[0]["level"] == "warning" and mine[0]["kind"] == "provider"


def test_provider_rejection_alarms_error_and_stops(client, db, ops, fake_uetds, alarms, caplog):
    driver_id = _driver(client, db, ops)
    _, code, leg = _assigned(client, db, ops, driver_id)
    now = leg.pickup_at - timedelta(minutes=115)
    fake_uetds.fail_next = uetds.UetdsRejected(f"plaka hatalı ({VALID_TC[:8]}***)")
    with caplog.at_level(logging.DEBUG):
        jobs.submit_uetds(db, now)
        for minutes in (6, 30, 60):
            jobs.submit_uetds(db, now + timedelta(minutes=minutes))
    sub = _sub(db, leg.id)
    assert sub.status == "hata" and sub.attempts == 1 and sub.next_attempt_at is None
    assert "plaka hatalı" in sub.last_error and _leg_ops(fake_uetds, leg.id) == []
    mine = _mine(alarms, leg.booking_id, "uetds_submit_failed")
    assert len(mine) == 1 and mine[0]["level"] == "error"
    assert VALID_TC not in caplog.text and VALID_TC not in json.dumps(mine, default=str)


def test_driver_without_tc_not_submitted_until_set(client, db, ops, fake_uetds, alarms):
    driver_id = _driver(client, db, ops, tc=None)
    _, code, leg = _assigned(client, db, ops, driver_id)
    now = leg.pickup_at - timedelta(minutes=115)
    jobs.submit_uetds(db, now)
    jobs.submit_uetds(db, now + timedelta(minutes=10))
    sub = _sub(db, leg.id)
    assert sub.status == "hata" and sub.last_error == "surucu_tc_eksik" and _leg_ops(fake_uetds, leg.id) == []
    mine = _mine(alarms, leg.booking_id, "uetds_submit_failed")
    assert len(mine) == 1 and mine[0]["level"] == "error"

    d = db.get(Driver, uuid.UUID(driver_id))
    d.national_id = "12345678901"  # geçersiz: yine gönderilmez
    db.commit()
    jobs.submit_uetds(db, now + timedelta(minutes=11))
    assert _leg_ops(fake_uetds, leg.id) == []
    d = db.get(Driver, uuid.UUID(driver_id))
    d.national_id = VALID_TC
    db.commit()
    jobs.submit_uetds(db, now + timedelta(minutes=12))
    assert _leg_ops(fake_uetds, leg.id) == ["create"] and _sub(db, leg.id).status == "gonderildi"
    assert len(_mine(alarms, leg.booking_id, "uetds_submit_failed")) == 1


def test_provider_off_does_nothing(client, db, ops, alarms, monkeypatch):
    from app.config import get_settings

    driver_id = _driver(client, db, ops)
    _, code, leg = _assigned(client, db, ops, driver_id)
    monkeypatch.setattr(get_settings(), "uetds_provider", "off")
    assert jobs.submit_uetds(db, leg.pickup_at - timedelta(minutes=100)) == 0
    assert _sub(db, leg.id) is None
    assert uetds_service.leg_status(db, db.get(BookingLeg, leg.id)) == "kapali"


def test_daily_rental_legs_submitted_per_day(client, db, ops, fake_uetds, alarms):
    from tests.test_k29_daily_rental import _book as _daily_book

    driver_id = _driver(client, db, ops)
    customer = otp_login(client, random_phone())
    r = _daily_book(client, customer, days=2)
    assert r.status_code == 201, r.text
    code = r.json()["booking_code"]
    pay(client, customer, code)
    b = _booking(db, code)
    r = client.post(f"{API}/admin/dispatch/bookings/{b.id}/assign-all", headers=ops, json={"driver_id": driver_id})
    assert r.status_code == 200, r.text
    b = _booking(db, code)
    day1, day2 = b.legs
    try:
        jobs.submit_uetds(db, day1.pickup_at - timedelta(minutes=119))
        assert _leg_ops(fake_uetds, day1.id) == ["create"] and _leg_ops(fake_uetds, day2.id) == []
        jobs.submit_uetds(db, day2.pickup_at - timedelta(minutes=119))
        assert _leg_ops(fake_uetds, day2.id) == ["create"]
        assert _sub(db, day1.id).trip_ref != _sub(db, day2.id).trip_ref
        assert fake_uetds.trips[_sub(db, day2.id).trip_ref].departure_at == day2.pickup_at
    finally:
        db.rollback()
        for leg in _booking(db, code).legs:  # açık günlük işler sonraki testlerin sürücü havuzunu doldurmasın
            leg.status = LegStatus.CANCELLED
        for sub in db.scalars(select(UetdsSubmission).where(UetdsSubmission.booking_leg_id.in_([day1.id, day2.id]))):
            sub.status = "iptal"
        db.commit()


# --- Görev 2 incelemesinden: silme anı -------------------------------------------


def test_purge_at_for_ignores_cancelled_legs():
    now = datetime(2026, 12, 5, 10, tzinfo=timezone.utc)

    class _Leg:
        def __init__(self, at, status=LegStatus.ASSIGNED):
            self.pickup_at, self.status = at, status

    class _B:
        legs = [_Leg(now), _Leg(now + timedelta(days=5), LegStatus.CANCELLED)]
        cancelled_at = None

    assert passengers.purge_at_for(_B(), now) == now + timedelta(hours=24)
    _B.legs = [_Leg(now, LegStatus.CANCELLED)]
    later = now + timedelta(days=2)
    assert passengers.purge_at_for(_B(), later) == later + timedelta(hours=24)


def test_cancel_day_reschedules_passenger_purge(client, db):
    from tests.test_k29_daily_rental import _book as _daily_book

    customer = otp_login(client, random_phone())
    r = _daily_book(client, customer, days=2)
    code = r.json()["booking_code"]
    pay(client, customer, code)
    b = _booking(db, code)
    day1, day2 = b.legs

    def purge_times():
        db.expire_all()
        return {p.purge_at for p in db.scalars(select(BookingPassenger).where(BookingPassenger.booking_id == b.id))}

    assert purge_times() == {day2.pickup_at + timedelta(hours=24)}
    r = client.post(f"{API}/me/bookings/{code}/days/{day2.id}/cancel", headers=customer, json={"reason": "plan"})
    assert r.status_code == 200, r.text
    try:
        assert purge_times() == {day1.pickup_at + timedelta(hours=24)}
    finally:
        db.rollback()
        for leg in _booking(db, code).legs:
            leg.status = LegStatus.CANCELLED
        db.commit()


# --- Görev 4 inceleme düzeltmeleri ------------------------------------------------


def test_cancel_during_first_submission_still_cancels_trip(client, db, ops, fake_uetds, alarms):
    """Yarış: ilk gönderim sürerken (yer tutucu, trip_ref yok) rezervasyon iptal edilir ve iptal işlemi sonucu
    görevin commit'inden sonra yazar. Kayıt `iptal` olup açık sefer bakanlıkta kalmamalı."""
    import threading
    import time

    from app.db import SessionLocal

    driver_id = _driver(client, db, ops)
    _, code, leg = _assigned(client, db, ops, driver_id)
    now = leg.pickup_at - timedelta(minutes=110)
    started, done = threading.Event(), threading.Event()
    errors: list[BaseException] = []

    def cancel_in_other_session():
        try:
            with SessionLocal() as other:
                row = other.get(BookingLeg, leg.id)
                row.status = LegStatus.CANCELLED
                uetds_service.queue_cancel(other, [row], now)  # kayıt satırını kilitler
                started.set()
                time.sleep(1.0)  # görev bu arada sonucu yazmaya çalışır
                other.commit()
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)
            started.set()
        finally:
            done.set()

    real_create = fake_uetds.create

    def create_with_concurrent_cancel(trip):
        ref = real_create(trip)
        if trip.ref == str(leg.id):
            threading.Thread(target=cancel_in_other_session, daemon=True).start()
            assert started.wait(10)
        return ref

    fake_uetds.create = create_with_concurrent_cancel
    jobs.submit_uetds(db, now)
    assert done.wait(10) and not errors, errors
    sub = _sub(db, leg.id)
    assert sub.trip_ref and sub.status == "gonderildi"  # sonuç kayboldu ya da "iptal" üstüne yazılmadı
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    assert _leg_ops(fake_uetds, leg.id) == ["create", "cancel"] and sub.trip_ref in fake_uetds.cancelled
    assert _sub(db, leg.id).status == "iptal"


def test_queue_cancel_keeps_in_flight_placeholder(client, db):
    code = _book(client, otp_login(client, random_phone())).json()["booking_code"]
    leg = _booking(db, code).legs[0]
    now = datetime.now(timezone.utc)
    lease = now + timedelta(minutes=5)
    db.add(UetdsSubmission(booking_leg_id=leg.id, status="hata", last_error=uetds_service.IN_FLIGHT, attempts=0,
                           next_attempt_at=lease))
    db.commit()
    uetds_service.queue_cancel(db, [leg], now)
    db.commit()
    sub = _sub(db, leg.id)
    # Kira kısaltılmaz: süren gönderim "yanıtı bilinmiyor" sayılmasın; sonuç yazılınca iptal edilir.
    assert sub.status == "hata" and sub.next_attempt_at == lease


def test_lease_covers_soap_calls():
    lease = uetds_service._lease
    assert lease("cancel", 0) == timedelta(minutes=5)
    # 30 yolcu: sefer + personel + 30 yolcu + olası geri alma = 33 istek × 15 sn zaman aşımı
    assert lease("create", 30) >= 33 * timedelta(seconds=15) + timedelta(seconds=30)
    assert lease("recreate", 30) > lease("create", 30)


def test_released_driver_cancels_trip_and_rearms_alarm(client, db, ops, fake_uetds, alarms):
    from app.services import dispatch

    first = _driver(client, db, ops)
    second = _driver(client, db, ops)
    _, code, leg = _assigned(client, db, ops, first)
    now = leg.pickup_at - timedelta(minutes=110)
    jobs.submit_uetds(db, now)
    ref = _sub(db, leg.id).trip_ref
    row = db.get(BookingLeg, leg.id)
    row.unassigned_alarm_at = now - timedelta(hours=1)
    db.commit()

    assert dispatch.release_driver(db, db.get(Driver, uuid.UUID(first)), actor_id=None, ip=None, now=now) >= 1
    db.commit()
    sub = _sub(db, leg.id)
    assert sub.status == "gonderildi" and sub.next_attempt_at == now and sub.attempts == 0
    assert db.get(BookingLeg, leg.id).unassigned_alarm_at is None
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    assert _leg_ops(fake_uetds, leg.id) == ["create", "cancel"] and fake_uetds.cancelled[ref] == "sürücü değişti"
    assert _sub(db, leg.id).status == "iptal"
    assert uetds_service.leg_status(db, db.get(BookingLeg, leg.id)) == "atanmamis"
    jobs.alarm_unassigned_legs(db, now + timedelta(minutes=1))
    assert len(_mine(alarms, leg.booking_id, "leg_unassigned")) == 1

    # Yeniden atanınca yeni sefer açılır.
    from app.models import DriverVehicleAssignment
    from app.models.enums import LegStatus as LS

    row = db.get(BookingLeg, leg.id)
    row.driver_id = uuid.UUID(second)
    row.vehicle_id = db.scalar(select(DriverVehicleAssignment.vehicle_id)
                               .where(DriverVehicleAssignment.driver_id == uuid.UUID(second)))
    row.status = LS.ASSIGNED
    db.commit()
    jobs.submit_uetds(db, now + timedelta(minutes=2))
    assert _leg_ops(fake_uetds, leg.id) == ["create", "cancel", "create"]
    sub = _sub(db, leg.id)
    assert sub.status == "gonderildi" and sub.trip_ref != ref and str(sub.driver_id) == second


def test_attempts_reset_after_tc_fixed_and_manual_retry(client, db, ops, fake_uetds, alarms):
    driver_id = _driver(client, db, ops, tc=None)
    _, code, leg = _assigned(client, db, ops, driver_id)
    now = leg.pickup_at - timedelta(minutes=115)
    jobs.submit_uetds(db, now)
    assert _sub(db, leg.id).attempts == 1
    d = db.get(Driver, uuid.UUID(driver_id))
    d.national_id = VALID_TC
    db.commit()
    fake_uetds.fail_next = ServiceUnavailable("U-ETDS yanıt vermedi")
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    sub = _sub(db, leg.id)
    assert sub.status == "hata" and sub.attempts == 1  # yeni dönem: 0'dan başladı
    levels = [a["level"] for a in _mine(alarms, leg.booking_id, "uetds_submit_failed")]
    assert levels == ["error", "warning"]

    # Kalıcı red → elle yeniden dene → yeniden denenir, ilk hatası yine alarm verir.
    fake_uetds.fail_next = uetds.UetdsRejected("plaka hatalı")
    jobs.submit_uetds(db, now + timedelta(minutes=7))
    assert _sub(db, leg.id).next_attempt_at is None
    jobs.submit_uetds(db, now + timedelta(minutes=8))
    assert _leg_ops(fake_uetds, leg.id) == []
    assert uetds_service.request_retry(db, leg.id, now + timedelta(minutes=9)) is not None
    db.commit()
    assert _sub(db, leg.id).attempts == 0
    jobs.submit_uetds(db, now + timedelta(minutes=9))
    assert _leg_ops(fake_uetds, leg.id) == ["create"] and _sub(db, leg.id).status == "gonderildi"
    assert uetds_service.request_retry(db, uuid.uuid4(), now) is None


def _release_and_reassign(client, db, ops, fake, *, second_tc: str | None):
    """Gönderilmiş bacağın sürücüsü kaldırılır (sefer iptal edilir) ve bacak ikinci sürücüye atanır."""
    from app.models import DriverVehicleAssignment
    from app.services import dispatch

    first = _driver(client, db, ops)
    second = _driver(client, db, ops, tc=second_tc)
    _, code, leg = _assigned(client, db, ops, first)
    now = leg.pickup_at - timedelta(minutes=110)
    jobs.submit_uetds(db, now)
    old_ref = _sub(db, leg.id).trip_ref
    dispatch.release_driver(db, db.get(Driver, uuid.UUID(first)), actor_id=None, ip=None, now=now)
    db.commit()
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    assert _leg_ops(fake, leg.id) == ["create", "cancel"] and _sub(db, leg.id).status == "iptal"
    row = db.get(BookingLeg, leg.id)
    row.driver_id = uuid.UUID(second)
    row.vehicle_id = db.scalar(select(DriverVehicleAssignment.vehicle_id)
                               .where(DriverVehicleAssignment.driver_id == uuid.UUID(second)))
    row.status = LegStatus.ASSIGNED
    db.commit()
    return leg, second, old_ref, now


def _old_ref_cancels(fake, ref) -> int:
    return sum(1 for op, r, _ in fake.calls if op == "cancel" and r == ref)


def test_recreate_after_release_failure_does_not_recancel_old_trip(client, db, ops, fake_uetds, alarms):
    leg, second, old_ref, now = _release_and_reassign(client, db, ops, fake_uetds, second_tc=VALID_TC)
    fake_uetds.fail_next = ServiceUnavailable("U-ETDS yanıt vermedi")
    jobs.submit_uetds(db, now + timedelta(minutes=2))
    sub = _sub(db, leg.id)
    assert sub.status == "hata" and sub.trip_ref is None and str(sub.driver_id) == second
    assert uetds_service.leg_status(db, db.get(BookingLeg, leg.id)) == "hata"
    jobs.submit_uetds(db, now + timedelta(minutes=8))
    sub = _sub(db, leg.id)
    assert sub.status == "gonderildi" and sub.trip_ref not in (None, old_ref) and str(sub.driver_id) == second
    assert _old_ref_cancels(fake_uetds, old_ref) == 1
    assert _leg_ops(fake_uetds, leg.id) == ["create", "cancel", "create"]  # sahte, başarısız çağrıyı kaydetmez


def test_reassigned_to_driver_without_tc_creates_once_tc_entered(client, db, ops, fake_uetds, alarms):
    leg, second, old_ref, now = _release_and_reassign(client, db, ops, fake_uetds, second_tc=None)
    jobs.submit_uetds(db, now + timedelta(minutes=2))
    sub = _sub(db, leg.id)
    assert sub.status == "hata" and sub.last_error == "surucu_tc_eksik" and sub.trip_ref is None
    d = db.get(Driver, uuid.UUID(second))
    d.national_id = VALID_TC
    db.commit()
    jobs.submit_uetds(db, now + timedelta(minutes=3))
    sub = _sub(db, leg.id)
    assert sub.status == "gonderildi" and sub.trip_ref != old_ref and str(sub.driver_id) == second
    assert _old_ref_cancels(fake_uetds, old_ref) == 1
    assert _leg_ops(fake_uetds, leg.id) == ["create", "cancel", "create"]


def _detail(client, ops, code_id):
    r = client.get(f"{API}/admin/bookings/{code_id}", headers=ops)
    assert r.status_code == 200, r.text
    return r.json()


def test_admin_sees_uetds_status_and_can_retry(client, db, ops, fake_uetds, alarms):
    driver_id = _driver(client, db, ops, tc=None)
    _, code, leg = _assigned(client, db, ops, driver_id)
    booking_id = str(leg.booking_id)
    now = leg.pickup_at - timedelta(minutes=115)

    # Gönderim zamanı gelmeden: bekliyor, hata yok. Yolcu kimliği maskeli.
    d = _detail(client, ops, booking_id)
    assert d["uetds"][0]["leg_id"] == str(leg.id)
    assert d["uetds"][0]["status"] == "bekliyor" and d["uetds"][0]["error"] is None
    assert d["passengers"] and all(p["id_number"].startswith("*") and len(p["id_number"]) >= 4
                                   for p in d["passengers"])
    plain = [p.id_number for p in db.get(Booking, uuid.UUID(booking_id)).passengers]
    assert all(x not in json.dumps(d) for x in plain)
    assert all(p["id_number"][-3:] == x[-3:] for p, x in zip(d["passengers"], plain))

    # Sürücü T.C.'si yok: hata + kod.
    jobs.submit_uetds(db, now)
    d = _detail(client, ops, booking_id)
    assert d["uetds"][0]["status"] == "hata" and d["uetds"][0]["error"] == "surucu_tc_eksik"

    # Elle yeniden dene: operasyon rolü; destek rolü yapamaz; olmayan bacak 404.
    support = staff_headers(client, db, ["destek"])
    assert client.post(f"{API}/admin/legs/{leg.id}/uetds/retry", headers=support).status_code == 403
    assert client.post(f"{API}/admin/legs/{uuid.uuid4()}/uetds/retry", headers=ops).status_code == 404
    d0 = db.get(Driver, uuid.UUID(driver_id))
    d0.national_id = VALID_TC
    db.commit()
    r = client.post(f"{API}/admin/legs/{leg.id}/uetds/retry", headers=ops)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "hata" and _sub(db, leg.id).attempts == 0
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    d = _detail(client, ops, booking_id)
    assert d["uetds"][0]["status"] == "gonderildi" and d["uetds"][0]["error"] is None

    # Gönderilmiş bacak yeniden denenemez (409) ve kayıt değişmez; kaydı olmayan bacak da 409.
    sent = _sub(db, leg.id)
    before = (sent.attempts, sent.next_attempt_at)
    r = client.post(f"{API}/admin/legs/{leg.id}/uetds/retry", headers=ops)
    assert r.status_code == 409 and r.json()["error"]["code"] == "uetds_not_retryable", r.text
    sent = _sub(db, leg.id)
    assert (sent.attempts, sent.next_attempt_at) == before and sent.status == "gonderildi"
    _, code2 = _paid(client, db)
    leg2 = _booking(db, code2).legs[0]
    assert client.post(f"{API}/admin/legs/{leg2.id}/uetds/retry", headers=ops).status_code == 409
    assert _detail(client, ops, str(leg2.booking_id))["uetds"][0]["status"] == "atanmamis"
    # Açık bırakılan atanmamış iş sürücü iş havuzunu (POOL_LIMIT) doldurmasın.
    db.get(BookingLeg, leg2.id).status = LegStatus.CANCELLED
    db.commit()


def test_admin_driver_national_id_set_mask_invalid(client, db, ops, fake_uetds, alarms):
    driver_id = _driver(client, db, ops, tc=None)
    url = f"{API}/admin/drivers/{driver_id}/national-id"
    assert client.get(f"{API}/admin/drivers/{driver_id}", headers=ops).json()["national_id_masked"] is None

    r = client.put(url, headers=ops, json={"national_id": "12345678901"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_tc_number", r.text
    assert db.get(Driver, uuid.UUID(driver_id)).national_id is None

    support = staff_headers(client, db, ["destek"])
    assert client.put(url, headers=support, json={"national_id": VALID_TC}).status_code == 403

    r = client.put(url, headers=ops, json={"national_id": VALID_TC})
    assert r.status_code == 200, r.text
    assert r.json()["national_id_masked"] == "********" + VALID_TC[-3:]
    db.expire_all()
    assert db.get(Driver, uuid.UUID(driver_id)).national_id == VALID_TC
    detail = client.get(f"{API}/admin/drivers/{driver_id}", headers=ops).json()
    assert detail["national_id_masked"] == "********" + VALID_TC[-3:] and VALID_TC not in json.dumps(detail)

    from app.models import AuditLog
    logs = list(db.scalars(select(AuditLog).where(AuditLog.action == "driver.national_id_set",
                                                  AuditLog.entity_id == driver_id)))
    assert len(logs) == 1 and VALID_TC not in json.dumps(logs[0].changes or {})


def test_admin_retry_cancelled_record_conflicts(client, db, ops, fake_uetds, alarms):
    driver_id = _driver(client, db, ops)
    _, code, leg = _assigned(client, db, ops, driver_id)
    now = leg.pickup_at - timedelta(minutes=115)
    jobs.submit_uetds(db, now)
    r = client.post(f"{API}/admin/bookings/{leg.booking_id}/cancel", headers=ops, json={"reason": "test iptali"})
    assert r.status_code == 200, r.text
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    assert _sub(db, leg.id).status == "iptal"
    r = client.post(f"{API}/admin/legs/{leg.id}/uetds/retry", headers=ops)
    assert r.status_code == 409 and r.json()["error"]["code"] == "uetds_not_retryable", r.text


def test_admin_national_id_wrong_length_is_domain_error(client, db, ops):
    driver_id = _driver(client, db, ops, tc=None)
    url = f"{API}/admin/drivers/{driver_id}/national-id"
    for bad in ("123", "1" * 12, "abcdefghijk"):
        r = client.put(url, headers=ops, json={"national_id": bad})
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_tc_number", (bad, r.text)


def test_mask_id_never_reveals_short_numbers():
    from app.api.admin.operations import _mask_id

    assert _mask_id("123") == "***" and _mask_id("1234") == "****" and _mask_id("") == ""
    assert _mask_id("12345") == "**345" and _mask_id("10000000146") == "********146"


# --- Son inceleme düzeltmeleri (2026-12-06) -----------------------------------------


def _reassign(db, leg_id, driver_id: str) -> None:
    from app.models import DriverVehicleAssignment

    row = db.get(BookingLeg, leg_id)
    row.driver_id = uuid.UUID(driver_id)
    row.vehicle_id = db.scalar(select(DriverVehicleAssignment.vehicle_id)
                               .where(DriverVehicleAssignment.driver_id == uuid.UUID(driver_id)))
    row.status = LegStatus.ASSIGNED
    db.commit()


def test_submit_due_stops_at_time_budget(client, db, ops, fake_uetds, alarms):
    driver_id = _driver(client, db, ops)
    _, code, leg = _assigned(client, db, ops, driver_id)
    now = leg.pickup_at - timedelta(minutes=115)

    # Bütçe ilk bacaktan önce doldu: hiçbir bacak işlenmez, sonraki çalıştırmaya kalır.
    ticks = iter([0.0] + [41.0] * 1000)
    assert uetds_service.submit_due(db, now, clock=lambda: next(ticks)) == 0
    assert _sub(db, leg.id) is None and _leg_ops(fake_uetds, leg.id) == []

    # Kira bacağa başlanan andan (çalıştırma başı + geçen süre) hesaplanır.
    from app.db import SessionLocal

    seen: list = []
    real_create = fake_uetds.create

    def create_and_read_lease(trip):
        if trip.ref == str(leg.id):
            with SessionLocal() as other:
                seen.append(other.scalar(select(UetdsSubmission.next_attempt_at)
                                         .where(UetdsSubmission.booking_leg_id == leg.id)))
        return real_create(trip)

    fake_uetds.create = create_and_read_lease
    ticks = iter([0.0] + [30.0] * 1000)
    assert uetds_service.submit_due(db, now, clock=lambda: next(ticks)) >= 1
    assert seen == [now + timedelta(seconds=30) + uetds_service._lease("create", 2)]
    assert _sub(db, leg.id).status == "gonderildi"


def test_submit_uetds_runs_last_in_minute_group():
    import inspect

    from app import worker

    runs = [line.strip() for line in inspect.getsource(worker.every_minute).splitlines() if "_run(" in line]
    assert runs[-1].startswith("_run(jobs.submit_uetds)")
    assert uetds_service.SUBMIT_BUDGET <= timedelta(seconds=45)


def test_short_passenger_list_is_error_not_sent(client, db, ops, fake_uetds, alarms):
    driver_id = _driver(client, db, ops)
    _, code, leg = _assigned(client, db, ops, driver_id)
    b = _booking(db, code)
    removed = max(b.passengers, key=lambda p: p.position)
    keep = dict(position=removed.position, first_name=removed.first_name, last_name=removed.last_name,
                nationality=removed.nationality, gender=removed.gender, id_number=removed.id_number,
                purge_at=removed.purge_at)
    db.delete(removed)  # 0029 öncesi rezervasyon gibi: yolcu listesi yolcu sayısından kısa
    db.commit()

    now = leg.pickup_at - timedelta(minutes=115)
    jobs.submit_uetds(db, now)
    jobs.submit_uetds(db, now + timedelta(minutes=10))
    sub = _sub(db, leg.id)
    assert sub.status == "hata" and sub.last_error == "yolcu_listesi_eksik" and _leg_ops(fake_uetds, leg.id) == []
    mine = _mine(alarms, leg.booking_id, "uetds_submit_failed")
    assert len(mine) == 1 and mine[0]["level"] == "error" and mine[0]["context"]["error"] == "yolcu_listesi_eksik"
    assert uetds_service.leg_status(db, db.get(BookingLeg, leg.id)) == "hata"
    assert _detail(client, ops, str(leg.booking_id))["uetds"][0]["error"] == "yolcu_listesi_eksik"

    # Liste tamamlanınca kendiliğinden gönderilir.
    db.add(BookingPassenger(booking_id=b.id, **keep))
    db.commit()
    jobs.submit_uetds(db, now + timedelta(minutes=11))
    assert _leg_ops(fake_uetds, leg.id) == ["create"] and _sub(db, leg.id).status == "gonderildi"
    assert len(fake_uetds.trips[_sub(db, leg.id).trip_ref].passengers) == 2


def test_rejected_cancel_after_release_shows_error_and_reassignment_recreates(client, db, ops, fake_uetds, alarms):
    from app.services import dispatch

    first = _driver(client, db, ops)
    second = _driver(client, db, ops)
    _, code, leg = _assigned(client, db, ops, first)
    now = leg.pickup_at - timedelta(minutes=110)
    jobs.submit_uetds(db, now)
    old_ref = _sub(db, leg.id).trip_ref
    dispatch.release_driver(db, db.get(Driver, uuid.UUID(first)), actor_id=None, ip=None, now=now)
    db.commit()
    fake_uetds.fail_next = uetds.UetdsRejected("sefer iptal edilemez")
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    sub = _sub(db, leg.id)
    assert sub.status == "hata" and sub.trip_ref == old_ref and sub.next_attempt_at is None
    assert uetds_service.leg_status(db, db.get(BookingLeg, leg.id)) == "hata"  # "atanmamış" değil
    jobs.submit_uetds(db, now + timedelta(minutes=2))
    assert _leg_ops(fake_uetds, leg.id) == ["create"]  # reddedilen iptal kendiliğinden yinelenmez

    # Yeni sürücüye atanınca eski sefer kapatılır, yenisi açılır (bildirilmeden kalmaz).
    _reassign(db, leg.id, second)
    jobs.submit_uetds(db, now + timedelta(minutes=3))
    sub = _sub(db, leg.id)
    assert _leg_ops(fake_uetds, leg.id) == ["create", "cancel", "create"] and old_ref in fake_uetds.cancelled
    assert sub.status == "gonderildi" and sub.trip_ref != old_ref and str(sub.driver_id) == second
    assert sub.error_driver_id is None


def test_permanent_error_then_reassignment_creates_once_per_assignment(client, db, ops, fake_uetds, alarms):
    first = _driver(client, db, ops)
    second = _driver(client, db, ops)
    _, code, leg = _assigned(client, db, ops, first)
    now = leg.pickup_at - timedelta(minutes=110)
    fake_uetds.fail_next = uetds.UetdsRejected("plaka hatalı")
    jobs.submit_uetds(db, now)
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    assert _sub(db, leg.id).status == "hata" and _leg_ops(fake_uetds, leg.id) == []

    # Yeni atama yeniden denenir; aynı atamayla yine reddedilirse her dakika yinelenmez.
    _reassign(db, leg.id, second)
    fake_uetds.fail_next = uetds.UetdsRejected("plaka hatalı")
    jobs.submit_uetds(db, now + timedelta(minutes=2))
    assert fake_uetds.fail_next is None  # denendi
    fake_uetds.fail_next = uetds.UetdsRejected("plaka hatalı")
    jobs.submit_uetds(db, now + timedelta(minutes=3))
    assert fake_uetds.fail_next is not None  # aynı atama: denenmedi
    fake_uetds.fail_next = None
    assert len(_mine(alarms, leg.booking_id, "uetds_submit_failed")) == 2

    _reassign(db, leg.id, first)
    jobs.submit_uetds(db, now + timedelta(minutes=4))
    sub = _sub(db, leg.id)
    assert sub.status == "gonderildi" and str(sub.driver_id) == first and _leg_ops(fake_uetds, leg.id) == ["create"]


def test_cancel_during_rejected_update_is_not_lost(client, db, ops, fake_uetds, alarms):
    from app.db import SessionLocal

    first = _driver(client, db, ops)
    second = _driver(client, db, ops)
    customer, code, leg = _assigned(client, db, ops, first)
    now = leg.pickup_at - timedelta(minutes=110)
    jobs.submit_uetds(db, now)
    ref = _sub(db, leg.id).trip_ref
    from app.models import DriverVehicleAssignment

    row = db.get(BookingLeg, leg.id)
    row.vehicle_id = db.scalar(select(DriverVehicleAssignment.vehicle_id)
                               .where(DriverVehicleAssignment.driver_id == uuid.UUID(second)))
    db.commit()

    def update_rejected_while_cancelled(trip_ref, trip):
        with SessionLocal() as other:  # güncelleme sürerken rezervasyon iptal edilir (kayıt kilitli değil)
            leg_row = other.get(BookingLeg, leg.id)
            leg_row.status = LegStatus.CANCELLED
            uetds_service.queue_cancel(other, [leg_row], now + timedelta(minutes=1))
            other.commit()
        raise uetds.UetdsRejected("sefer güncellenemez")

    fake_uetds.update = update_rejected_while_cancelled
    jobs.submit_uetds(db, now + timedelta(minutes=1))
    sub = _sub(db, leg.id)
    assert sub.status == "hata" and sub.trip_ref == ref
    assert sub.next_attempt_at == now + timedelta(minutes=6)  # iptal kuyruğu kaybolmadı
    jobs.submit_uetds(db, now + timedelta(minutes=7))
    assert ref in fake_uetds.cancelled and _sub(db, leg.id).status == "iptal"


def test_cancel_day_queues_uetds_cancel(client, db, ops, fake_uetds, alarms):
    from tests.test_k29_daily_rental import _book as _daily_book

    driver_id = _driver(client, db, ops)
    customer = otp_login(client, random_phone())
    r = _daily_book(client, customer, days=2)
    assert r.status_code == 201, r.text
    code = r.json()["booking_code"]
    pay(client, customer, code)
    b = _booking(db, code)
    r = client.post(f"{API}/admin/dispatch/bookings/{b.id}/assign-all", headers=ops, json={"driver_id": driver_id})
    assert r.status_code == 200, r.text
    day1, day2 = _booking(db, code).legs
    try:
        jobs.submit_uetds(db, day1.pickup_at - timedelta(minutes=119))
        jobs.submit_uetds(db, day2.pickup_at - timedelta(minutes=119))
        ref1, ref2 = _sub(db, day1.id).trip_ref, _sub(db, day2.id).trip_ref
        r = client.post(f"{API}/me/bookings/{code}/days/{day2.id}/cancel", headers=customer, json={"reason": "plan"})
        assert r.status_code == 200, r.text
        sub2 = _sub(db, day2.id)
        assert sub2.status == "gonderildi" and sub2.next_attempt_at is not None  # iptal kuyruğunda
        jobs.submit_uetds(db, day2.pickup_at - timedelta(minutes=118))
        assert ref2 in fake_uetds.cancelled and _sub(db, day2.id).status == "iptal"
        assert ref1 not in fake_uetds.cancelled and _sub(db, day1.id).status == "gonderildi"
    finally:
        db.rollback()
        for leg in _booking(db, code).legs:  # açık günlük iş sonraki testlerin sürücü havuzunu doldurmasın
            leg.status = LegStatus.CANCELLED
        db.commit()


def test_crashed_first_submission_of_cancelled_leg_needs_check(client, db, ops, fake_uetds, alarms):
    driver_id = _driver(client, db, ops)
    customer, code, leg = _assigned(client, db, ops, driver_id)
    now = leg.pickup_at - timedelta(minutes=110)
    # İlk gönderim sırasında işçi çöktü: yer tutucu kaldı, kira doldu; bakanlıkta sefer açılmış olabilir.
    db.add(UetdsSubmission(booking_leg_id=leg.id, status="hata", last_error=uetds_service.IN_FLIGHT, attempts=0,
                           next_attempt_at=now - timedelta(minutes=1)))
    db.commit()
    r = client.post(f"{API}/me/bookings/{code}/cancel", headers=customer, json={"reason": "plan değişti"})
    assert r.status_code == 200, r.text
    assert uetds_service.leg_status(db, db.get(BookingLeg, leg.id)) == "bekliyor"
    jobs.submit_uetds(db, now)
    sub = _sub(db, leg.id)
    assert sub.status == "hata" and sub.last_error == uetds_service.UNCERTAIN and sub.next_attempt_at is None
    assert _leg_ops(fake_uetds, leg.id) == []
    assert uetds_service.leg_status(db, db.get(BookingLeg, leg.id)) == "hata"


def test_passenger_name_control_characters_rejected(client):
    headers = otp_login(client, random_phone())
    for name in ("An\x00na", "Anna\n", "Anna\tMaria", "\x7fAnna"):
        bad = passenger_list(2)
        bad[0]["first_name"] = name
        assert _book(client, headers, passengers=bad).status_code == 422, repr(name)


def test_purge_clears_uetds_error_message(client, db):
    from app.retention import POLICY

    code = _book(client, otp_login(client, random_phone())).json()["booking_code"]
    b = _booking(db, code)
    leg = b.legs[0]
    db.add(UetdsSubmission(booking_leg_id=leg.id, status="hata", attempts=1,
                           last_error="Yolcu Anna Schmidt0 kimlik doğrulanamadı"))
    for p in b.passengers:
        p.purge_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    jobs.purge_passenger_identities(db, datetime.now(timezone.utc))
    db.commit()
    assert _passenger_rows(db, code) == 0
    sub = _sub(db, leg.id)
    assert sub.last_error is None and sub.status == "hata"
    assert any("drivers.national_id" in rule.data for rule in POLICY)


def test_anonymize_clears_uetds_error_message(client, db):
    from app.models import Customer
    from app.services import privacy

    headers = otp_login(client, random_phone())
    code = _book(client, headers).json()["booking_code"]
    b = _booking(db, code)
    leg = b.legs[0]
    db.add(UetdsSubmission(booking_leg_id=leg.id, status="hata", attempts=1,
                           last_error="Yolcu Anna Schmidt0 kimlik doğrulanamadı"))
    db.commit()
    client.post(f"{API}/me/bookings/{code}/cancel", headers=headers, json={"reason": "x"})
    db.expire_all()
    b = _booking(db, code)
    privacy.anonymize_customer(db, db.get(Customer, b.customer_id), datetime.now(timezone.utc))
    db.commit()
    assert _passenger_rows(db, code) == 0 and _sub(db, leg.id).last_error is None
