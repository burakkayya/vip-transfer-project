"""K-92: uygulaması olmayan müşteriye WhatsApp/SMS bildirimi, destek hatları, maskeli arama."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import delete, select

from app.models import BookingLeg, CallSession, OutboundMessage, SystemSetting
from app.providers import calls as call_provider
from app.providers import whatsapp as wa
from app.services import customer_alerts, jobs, system_settings
from tests.conftest import booking_body, otp_login, pay, random_phone, staff_headers
from tests.test_api_driver_admin import onboard_driver, ops  # noqa: F401 - fikstür
from tests.trip_clock import relaxed_trip_clock  # noqa: F401 - fikstür

API = "/api/v1"
pytestmark = pytest.mark.usefixtures("relaxed_trip_clock")
SECRET = "test-webhook-secret-0123456789"


@pytest.fixture
def whatsapp_on(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "whatsapp_provider", "console")
    monkeypatch.setattr(get_settings(), "whatsapp_webhook_secret", SECRET)
    wa.get_whatsapp_sender.cache_clear()
    yield wa.get_whatsapp_sender()
    wa.get_whatsapp_sender.cache_clear()


@pytest.fixture
def calls_on(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "call_provider", "console")
    call_provider.get_call_bridge.cache_clear()
    yield call_provider.get_call_bridge()
    call_provider.get_call_bridge.cache_clear()


@pytest.fixture
def support_cleanup(db):
    yield
    db.execute(delete(SystemSetting).where(SystemSetting.key.in_(
        [*system_settings.SUPPORT_PHONE_KEYS, "support_hours"])))
    db.commit()


def _setup(client, ops_headers, *, hours_ahead=6, phone=None):
    driver, _ = onboard_driver(client, ops_headers, online=False)
    phone = phone or random_phone()
    customer = otp_login(client, phone)
    r = client.post(f"{API}/me/bookings", headers=customer, json=booking_body(client, hours_ahead=hours_ahead))
    assert r.status_code == 201, r.text
    code = r.json()["booking_code"]
    pay(client, customer, code)
    job = next(j for j in client.get(f"{API}/driver/jobs", headers=driver).json() if j["booking_code"] == code)
    trip = client.post(f"{API}/driver/jobs/{job['leg_id']}/accept", headers=driver)
    assert trip.status_code == 200, trip.text
    return driver, customer, phone, code, job["leg_id"]


def _wait():
    customer_alerts.drain()


def _messages(db, leg_id):
    _wait()
    db.expire_all()
    return db.scalars(select(OutboundMessage).where(OutboundMessage.booking_leg_id == leg_id)
                      .order_by(OutboundMessage.created_at)).all()


# --- Uygulaması olmayan müşteriye bildirim ---------------------------------------------------


def test_no_app_customer_gets_whatsapp_template_when_driver_assigned(client, db, ops, whatsapp_on, sms_outbox):
    _, _, phone, code, leg_id = _setup(client, ops)
    _wait()
    sent = [m for m in whatsapp_on.outbox if m["phone"] == phone]
    assert [m["template"] for m in sent] == ["gt_driver_assigned"]
    params = sent[0]["params"]
    assert sent[0]["language"] == "de"
    assert params["booking_code"] == code and params["link"].endswith(f"/de/bookings/{code}")
    assert params["driver"] == "Mehmet" and params["plate"] and params["vehicle"]
    assert set(params) == set(customer_alerts.template_params("driver_assigned", "de"))
    rows = _messages(db, leg_id)
    assert [(r.channel, r.status, r.code) for r in rows] == [("whatsapp", "sending", "driver_assigned")]
    assert rows[0].phone_index and phone not in (rows[0].phone_index or "")
    assert not [t for p, t in sms_outbox if p == phone and "Mehmet" in t]  # WhatsApp gönderildi, SMS beklemede


def test_whatsapp_off_sends_sms_with_link_and_help_line(client, db, ops, sms_outbox, support_cleanup):
    admin = staff_headers(client, db, ["admin"])
    assert client.put(f"{API}/admin/settings/support_whatsapp", headers=admin,
                      json={"value": "+90 532 000 11 22"}).json()["value"] == "+905320001122"
    _, _, phone, code, leg_id = _setup(client, ops)
    _wait()
    texts = [t for p, t in sms_outbox if p == phone]
    assert any("Mehmet" in t and f"/de/bookings/{code}" in t and "Hilfe: https://wa.me/905320001122" in t
               for t in texts), texts
    # Onay SMS'i de destek satırını taşır.
    assert any(t.endswith("Hilfe: https://wa.me/905320001122") and "Mehmet" not in t for t in texts), texts
    assert [(r.channel, r.status) for r in _messages(db, leg_id)] == [("sms", "sent")]


def test_app_customer_gets_push_only(client, db, ops, whatsapp_on, sms_outbox):
    driver, _ = onboard_driver(client, ops, online=False)
    phone = random_phone()
    customer = otp_login(client, phone)
    token = "fcm-" + "a" * 60
    assert client.post(f"{API}/me/push-token", headers=customer, json={"token": token}).status_code == 204
    r = client.post(f"{API}/me/bookings", headers=customer, json=booking_body(client, hours_ahead=6))
    code = r.json()["booking_code"]
    pay(client, customer, code)
    job = next(j for j in client.get(f"{API}/driver/jobs", headers=driver).json() if j["booking_code"] == code)
    assert client.post(f"{API}/driver/jobs/{job['leg_id']}/accept", headers=driver).status_code == 200
    _wait()
    assert not [m for m in whatsapp_on.outbox if m["phone"] == phone]
    # K-102: haber push ile gitti; uygulama onaylamazsa WhatsApp/SMS'e düşecek satır bekler.
    assert {m.status for m in _messages(db, job["leg_id"])} == {"push_wait"}


def test_rejected_whatsapp_falls_back_to_sms_at_once(client, db, ops, whatsapp_on, sms_outbox):
    phone = random_phone()
    whatsapp_on.fail_numbers.add(phone)
    _, _, _, _, leg_id = _setup(client, ops, phone=phone)
    rows = _messages(db, leg_id)
    assert rows[0].status == "failed" and rows[0].sms_fallback_at is not None
    assert any("Mehmet" in t for p, t in sms_outbox if p == phone)


def test_undelivered_whatsapp_is_repeated_by_sms_once(client, db, ops, whatsapp_on, sms_outbox):
    _, _, phone, _, leg_id = _setup(client, ops)
    msg = _messages(db, leg_id)[0]
    now = datetime.now(timezone.utc)
    assert jobs.whatsapp_sms_fallback(db, now) == 0  # süre dolmadı
    assert jobs.whatsapp_sms_fallback(db, now + timedelta(minutes=6)) >= 1
    db.commit()
    assert sum(1 for p, t in sms_outbox if p == phone and "Mehmet" in t) == 1
    jobs.whatsapp_sms_fallback(db, now + timedelta(minutes=7))
    db.commit()
    assert sum(1 for p, t in sms_outbox if p == phone and "Mehmet" in t) == 1  # bir kez
    assert db.get(OutboundMessage, msg.id).sms_fallback_at is not None


def test_delivered_whatsapp_is_not_repeated(client, db, ops, whatsapp_on, sms_outbox):
    _, _, phone, _, leg_id = _setup(client, ops)
    msg = _messages(db, leg_id)[0]
    r = client.post(f"{API}/webhooks/netgsm/whatsapp/{SECRET}",
                    json={"id": msg.provider_message_id, "status": "delivered", "recipient_id": phone.lstrip("+")})
    assert r.status_code == 200
    assert _messages(db, leg_id)[0].status == "delivered"
    # Daha eski "sent" bildirimi durumu geri almaz.
    client.post(f"{API}/webhooks/netgsm/whatsapp/{SECRET}", json={"id": msg.provider_message_id, "status": "sent"})
    assert _messages(db, leg_id)[0].status == "delivered"
    jobs.whatsapp_sms_fallback(db, datetime.now(timezone.utc) + timedelta(minutes=30))
    db.commit()
    assert not [t for p, t in sms_outbox if p == phone and "Mehmet" in t]


def test_webhook_failed_status_matched_by_phone_sends_sms(client, db, ops, whatsapp_on, sms_outbox):
    _, _, phone, _, leg_id = _setup(client, ops)
    payload = {"statuses": [{"id": "wamid.FARKLI", "status": "failed", "recipient_id": phone.lstrip("+"),
                             "errors": [{"code": 131026, "title": "Message undeliverable"}]}]}
    assert client.post(f"{API}/webhooks/netgsm/whatsapp/{SECRET}", json=payload).status_code == 200
    row = _messages(db, leg_id)[0]
    assert row.status == "failed" and "131026" in row.error and row.sms_fallback_at is not None
    assert any("Mehmet" in t for p, t in sms_outbox if p == phone)


def test_webhook_requires_secret(client, whatsapp_on):
    assert client.post(f"{API}/webhooks/netgsm/whatsapp/yanlis", json={}).status_code == 404


def test_webhook_closed_without_secret(client):
    assert client.post(f"{API}/webhooks/netgsm/whatsapp/", json={}).status_code in (404, 405)
    assert client.post(f"{API}/webhooks/netgsm/whatsapp/herhangi", json={}).status_code == 404


def test_driver_messages_alert_offline_customer_at_most_every_15_minutes(client, db, ops, whatsapp_on):
    driver, _, phone, _, leg_id = _setup(client, ops)
    for text in ("Merhaba", "Çıkıştayım"):
        assert client.post(f"{API}/driver/trips/{leg_id}/messages", headers=driver,
                           json={"body": text}).status_code == 201
    _wait()
    sent = [m for m in whatsapp_on.outbox if m["phone"] == phone and m["template"] == "gt_new_message_offline"]
    assert len(sent) == 1 and sent[0]["params"]["driver"] == "Mehmet"
    assert "Merhaba" not in str(sent[0]["params"])  # mesaj metni iletiye kopyalanmaz (PRIV-04)


def test_template_bodies_are_meta_compatible():
    for key in customer_alerts.OFFLINE_KEYS:
        for lang in ("tr", "en", "de", "ru", "es", "fr", "it", "pt", "ar", "zh", "ja", "ko"):
            body = customer_alerts.template_body(key, lang)
            assert not body.rstrip().endswith("}}") and not body.startswith("{{"), (key, lang)
            assert "}}{{" not in body, (key, lang)
            assert "{color}" not in body and "{{color}}" not in body
            params = customer_alerts.template_params(key, lang)
            assert {"booking_code", "link", "help"} <= set(params)
            assert all(p.islower() for p in params)


def test_netgsm_whatsapp_request_format(monkeypatch):
    seen = {}

    def fake_post(url, json=None, auth=None, timeout=None, **_):
        seen.update(url=url, body=json, auth=auth)
        return httpx.Response(200, json={"status": True, "data": {"id": "abc-1", "status": "sending"}},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(wa.httpx, "post", fake_post)
    sender = wa.NetgsmWhatsApp("user1", "pass1", "908500000000")
    assert sender.send_template("+905321112233", "gt_driver_arrived", "tr", {"plate": "07 X 1"}) == "abc-1"
    assert seen["url"].endswith("/v1/netgsm/whatsapp/messages/template") and seen["auth"] == ("user1", "pass1")
    assert seen["body"] == {"to": "905321112233", "template": "gt_driver_arrived", "language": "tr",
                            "from": "908500000000", "components": [{"type": "body", "parameters": [
                                {"type": "text", "parameter_name": "plate", "text": "07 X 1"}]}]}


def test_netgsm_whatsapp_rejection_raises(monkeypatch):
    monkeypatch.setattr(wa.httpx, "post", lambda url, **_: httpx.Response(
        400, json={"status": False, "message": "Template PENDING"}, request=httpx.Request("POST", url)))
    with pytest.raises(wa.WhatsAppError):
        wa.NetgsmWhatsApp("u", "p").send_template("+905321112233", "gt_x", "tr", {})


# --- Destek hatları -------------------------------------------------------------------------


def test_support_lines_are_set_by_admin_and_shown(client, db, ops, support_cleanup):
    admin = staff_headers(client, db, ["admin"])
    empty = client.get(f"{API}/support").json()
    assert empty == {"phone": None, "whatsapp": None, "whatsapp_url": None, "hours": None}
    bad = client.put(f"{API}/admin/settings/support_phone", headers=admin, json={"value": "0532 abc"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_setting_value"
    assert client.put(f"{API}/admin/settings/support_hours", headers=admin,
                      json={"value": "<script>"}).status_code == 400
    for key, value in (("support_phone", "+90 242 000 00 00"), ("support_whatsapp", "+905320001122"),
                       ("support_hours", "08:00-24:00"), ("driver_ops_whatsapp", "+905329998877")):
        assert client.put(f"{API}/admin/settings/{key}", headers=admin, json={"value": value}).status_code == 200
    assert client.get(f"{API}/support").json() == {
        "phone": "+902420000000", "whatsapp": "+905320001122", "whatsapp_url": "https://wa.me/905320001122",
        "hours": "08:00-24:00"}
    driver, _ = onboard_driver(client, ops, online=False)
    ops_line = client.get(f"{API}/driver/support", headers=driver).json()
    assert ops_line["whatsapp_url"] == "https://wa.me/905329998877" and ops_line["phone"] is None
    assert client.get(f"{API}/driver/support").status_code == 401
    # Boş değer kanalı kapatır.
    assert client.put(f"{API}/admin/settings/support_phone", headers=admin, json={"value": " "}).json()["value"] == ""
    assert client.get(f"{API}/support").json()["phone"] is None


# --- Maskeli arama --------------------------------------------------------------------------


def test_calls_hidden_and_refused_when_provider_off(client, db, ops):
    driver, customer, _, code, leg_id = _setup(client, ops, hours_ahead=2.5)
    leg = client.get(f"{API}/me/bookings/{code}", headers=customer).json()["legs"][0]
    assert leg["call_available"] is False and leg["call_opens_at"] is None  # boş vaat yazılmaz
    trip = client.get(f"{API}/driver/trips/{leg_id}", headers=driver).json()
    assert trip["call_available"] is False and trip["call_opens_at"] is None
    r = client.post(f"{API}/me/bookings/{code}/call", headers=customer)
    assert r.status_code == 503 and r.json()["error"]["code"] == "calls_unavailable"


def test_customer_calls_driver_through_santral(client, db, ops, calls_on):
    driver, customer, phone, code, leg_id = _setup(client, ops, hours_ahead=2.5)
    leg = client.get(f"{API}/me/bookings/{code}", headers=customer).json()["legs"][0]
    assert leg["call_available"] is True and leg["call_opens_at"]
    r = client.post(f"{API}/me/bookings/{code}/call", headers=customer)
    assert r.status_code == 200, r.text
    assert r.json() == {"status": "calling", "leg_id": leg_id}
    call = calls_on.outbox[-1]
    assert call["first"] == phone and call["second"] != phone  # önce müşteri çalar, sonra sürücüye bağlanır
    row = db.scalar(select(CallSession).where(CallSession.booking_leg_id == leg_id))
    assert row.initiator == "customer" and row.status == "started" and row.provider_ref == call["id"]


def test_driver_calls_customer_and_other_driver_cannot(client, db, ops, calls_on):
    driver, _, phone, _, leg_id = _setup(client, ops, hours_ahead=2.5)
    trip = client.get(f"{API}/driver/trips/{leg_id}", headers=driver).json()
    assert trip["call_available"] is True
    assert client.post(f"{API}/driver/trips/{leg_id}/call", headers=driver).status_code == 200
    assert calls_on.outbox[-1]["second"] == phone
    other, _ = onboard_driver(client, ops, online=False)
    assert client.post(f"{API}/driver/trips/{leg_id}/call", headers=other).status_code == 404


def test_call_window_opens_before_pickup(client, db, ops, calls_on):
    _, customer, _, code, _ = _setup(client, ops, hours_ahead=6)
    leg = client.get(f"{API}/me/bookings/{code}", headers=customer).json()["legs"][0]
    assert leg["call_available"] is False and leg["call_opens_at"]
    r = client.post(f"{API}/me/bookings/{code}/call", headers=customer)
    assert r.status_code == 409 and r.json()["error"]["code"] == "call_too_early"
    assert calls_on.outbox == [] or all(c["ref"] for c in calls_on.outbox)


def test_calls_are_rate_limited_and_closed_after_trip(client, db, ops, calls_on, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "call_max_per_hour", 2)
    driver, customer, _, code, leg_id = _setup(client, ops, hours_ahead=2.5)
    for _ in range(2):
        assert client.post(f"{API}/me/bookings/{code}/call", headers=customer).status_code == 200
    r = client.post(f"{API}/me/bookings/{code}/call", headers=customer)
    assert r.status_code == 429 and r.json()["error"]["code"] == "call_rate_limited"
    # Sürücünün sınırı ayrı sayılır.
    assert client.post(f"{API}/driver/trips/{leg_id}/call", headers=driver).status_code == 200
    db.execute(BookingLeg.__table__.update().where(BookingLeg.id == leg_id).values(status="bitti"))
    db.commit()
    r = client.post(f"{API}/driver/trips/{leg_id}/call", headers=driver)
    assert r.status_code == 409 and r.json()["error"]["code"] == "call_not_allowed"


def test_failed_call_is_recorded(client, db, ops, calls_on):
    calls_on.fail = True
    _, customer, _, code, leg_id = _setup(client, ops, hours_ahead=2.5)
    r = client.post(f"{API}/me/bookings/{code}/call", headers=customer)
    assert r.status_code == 503 and r.json()["error"]["code"] == "call_failed"
    db.expire_all()
    row = db.scalar(select(CallSession).where(CallSession.booking_leg_id == leg_id))
    assert row.status == "failed"


def test_other_customer_cannot_call(client, ops, calls_on):
    _, _, _, code, _ = _setup(client, ops, hours_ahead=2.5)
    stranger = otp_login(client, random_phone())
    assert client.post(f"{API}/me/bookings/{code}/call", headers=stranger).status_code == 404


def test_santral_number_format():
    assert call_provider.santral_number("+905321112233") == "5321112233"
    assert call_provider.santral_number("+4915112345678") == "004915112345678"


def test_netsantral_linkup_request(monkeypatch):
    seen = {}

    def fake_get(url, params=None, timeout=None, **_):
        seen.update(url=url, params=params)
        return httpx.Response(200, json={"status": "Success", "unique_id": "sip3-1.2", "crm_id": params["crm_id"]},
                              request=httpx.Request("GET", url))

    monkeypatch.setattr(call_provider.httpx, "get", fake_get)
    bridge = call_provider.NetgsmLinkup("8500000000", "pw", "8500000000", 25)
    assert bridge.bridge("+905321112233", "+4915112345678", "ref-1") == "sip3-1.2"
    assert seen["url"] == "https://crmsntrl.netgsm.com.tr/8500000000/linkup"
    assert seen["params"]["caller"] == "5321112233" and seen["params"]["called"] == "004915112345678"
    assert seen["params"]["trunk"] == "8500000000" and seen["params"]["originate_order"] == "if"
    monkeypatch.setattr(call_provider.httpx, "get", lambda url, **_: httpx.Response(
        200, json={"status": "Error", "code": "30", "message": "x"}, request=httpx.Request("GET", url)))
    with pytest.raises(call_provider.CallError):
        bridge.bridge("+905321112233", "+905321112234", "ref-2")


def test_prod_requires_webhook_secret_and_trunk():
    from app.config import Settings

    netgsm = {"sms_provider": "netgsm", "netgsm_usercode": "u", "netgsm_password": "p", "netgsm_header": "H"}
    base = Settings().model_dump()
    with pytest.raises(ValueError, match="WHATSAPP_WEBHOOK_SECRET"):
        Settings.model_validate({**base, **netgsm, "whatsapp_provider": "netgsm"})._prod_checks()
    with pytest.raises(ValueError, match="NETSANTRAL_TRUNK"):
        Settings.model_validate({**base, **netgsm, "call_provider": "netgsm"})._prod_checks()


def test_retention_purges_old_contact_records(client, db, ops, whatsapp_on, calls_on):
    from app import retention

    _, customer, _, code, leg_id = _setup(client, ops, hours_ahead=2.5)
    assert client.post(f"{API}/me/bookings/{code}/call", headers=customer).status_code == 200
    now = datetime.now(timezone.utc)

    def age(model, days):
        db.execute(model.__table__.update().where(model.booking_leg_id == leg_id)
                   .values(created_at=now - timedelta(days=days)))
        db.commit()

    age(OutboundMessage, 31)
    age(CallSession, 31)
    retention.purge(db, now)
    db.commit()
    assert _messages(db, leg_id) == []
    assert db.scalar(select(CallSession).where(CallSession.booking_leg_id == leg_id)) is not None
    age(CallSession, 181)
    retention.purge(db, now)
    db.commit()
    assert db.scalar(select(CallSession).where(CallSession.booking_leg_id == leg_id)) is None


def test_rolled_back_event_sends_nothing(client, db, ops, whatsapp_on, sms_outbox):
    """Gönderim commit sonrasıdır: geri alınan işlemin bildirimi gitmez."""
    from app.services import trip_updates

    _, _, phone, _, leg_id = _setup(client, ops)
    _wait()
    before = len(whatsapp_on.outbox)
    leg = db.get(BookingLeg, leg_id)
    trip_updates.to_customer(db, leg, "driver_arrived")
    db.rollback()
    _wait()
    assert len(whatsapp_on.outbox) == before
    assert not [r for r in _messages(db, leg_id) if r.code == "driver_arrived"]


def test_lost_queued_message_is_sent_by_worker(client, db, ops, sms_outbox):
    _, _, phone, _, leg_id = _setup(client, ops)
    msg = _messages(db, leg_id)[0]
    db.execute(OutboundMessage.__table__.update().where(OutboundMessage.id == msg.id).values(status="queued"))
    db.commit()
    count = sum(1 for p, t in sms_outbox if p == phone and "Mehmet" in t)
    jobs.whatsapp_sms_fallback(db, datetime.now(timezone.utc) + timedelta(minutes=3))
    db.commit()
    assert sum(1 for p, t in sms_outbox if p == phone and "Mehmet" in t) == count + 1
    assert db.get(OutboundMessage, msg.id).status == "sent"


def test_late_status_by_phone_does_not_mark_newer_message(client, db, ops, whatsapp_on, sms_outbox):
    """Kimlik eşleşmezse "read" ve "sent" numarayla eşlenmez; "delivered" en eski bekleyen iletiye yazılır."""
    from app.services import trip_updates

    _, _, phone, _, leg_id = _setup(client, ops)
    trip_updates.to_customer(db, db.get(BookingLeg, leg_id), "driver_arrived")
    db.commit()
    first, second = _messages(db, leg_id)
    recipient = phone.lstrip("+")
    client.post(f"{API}/webhooks/netgsm/whatsapp/{SECRET}", json={"id": "wamid.X", "status": "read",
                                                                   "recipient_id": recipient})
    assert [m.status for m in _messages(db, leg_id)] == ["sending", "sending"]
    client.post(f"{API}/webhooks/netgsm/whatsapp/{SECRET}", json={"id": "wamid.Y", "status": "delivered",
                                                                   "recipient_id": recipient})
    rows = {m.id: m.status for m in _messages(db, leg_id)}
    assert rows[first.id] == "delivered" and rows[second.id] == "sending"


def test_failed_after_delivered_is_ignored_and_bad_errors_tolerated(client, db, ops, whatsapp_on, sms_outbox):
    _, _, phone, _, leg_id = _setup(client, ops)
    msg = _messages(db, leg_id)[0]
    url = f"{API}/webhooks/netgsm/whatsapp/{SECRET}"
    assert client.post(url, json={"id": msg.provider_message_id, "status": "delivered"}).status_code == 200
    r = client.post(url, json={"id": msg.provider_message_id, "status": "failed", "errors": {"code": 1}})
    assert r.status_code == 200
    assert _messages(db, leg_id)[0].status == "delivered"
    assert not [t for p, t in sms_outbox if p == phone and "Mehmet" in t]


def test_call_refused_on_cancelled_leg(client, db, ops, calls_on):
    _, customer, _, code, leg_id = _setup(client, ops, hours_ahead=2.5)
    db.execute(BookingLeg.__table__.update().where(BookingLeg.id == leg_id).values(status="iptal"))
    db.commit()
    r = client.post(f"{API}/me/bookings/{code}/call", headers=customer)
    assert r.status_code == 409 and r.json()["error"]["code"] == "call_not_allowed"


def test_anonymize_deletes_notification_records_and_export_lists_them(client, db, ops, whatsapp_on, calls_on):
    from app.models import Booking, Customer
    from app.services import data_export, privacy

    _, customer, _, code, leg_id = _setup(client, ops, hours_ahead=2.5)
    assert client.post(f"{API}/me/bookings/{code}/call", headers=customer).status_code == 200
    _wait()
    booking = db.scalar(select(Booking).where(Booking.booking_code == code))
    c = db.get(Customer, booking.customer_id)
    export = data_export.build_customer_export(db, c, datetime.now(timezone.utc))
    assert export["notifications_sent"][0]["channel"] == "whatsapp"
    assert "sms_text" not in export["notifications_sent"][0]
    assert export["calls"][0]["status"] == "started"
    assert any("WhatsApp" in r for r in export["recipients"]) and any("Netsantral" in r for r in export["recipients"])
    db.execute(BookingLeg.__table__.update().where(BookingLeg.id == leg_id).values(status="bitti"))
    db.execute(Booking.__table__.update().where(Booking.id == booking.id).values(status="tamamlandi"))
    db.commit()
    privacy.anonymize_customer(db, c, datetime.now(timezone.utc))
    db.commit()
    assert _messages(db, leg_id) == []
