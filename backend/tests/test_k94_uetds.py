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
