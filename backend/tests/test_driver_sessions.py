"""K-90: sürücü web oturumu 14 gün, yeni cihaz SMS'i, oturum listesi ve tüm cihazlardan çıkış."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import AuditLog, AuthSession
from app.services import devices
from tests.conftest import random_phone, staff_headers

API = "/api/v1"
EDGE = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36 Edg/130.0"
EDGE_NEW = EDGE.replace("130", "131")
CHROME_MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
OKHTTP = "okhttp/4.12.0"


def _login(client, outbox, phone, *, ua, app=None, purpose="driver"):
    headers = {"user-agent": ua}
    if app:
        headers["x-client-app"] = app
    r = client.post(f"{API}/auth/otp/request", headers=headers, json={"phone": phone, "purpose": purpose})
    assert r.status_code == 200, r.text
    code = next(text for p, text in reversed(outbox) if p == phone and "yeni bir cihazdan" not in text).split(": ")[1][:6]
    r = client.post(f"{API}/auth/otp/verify", headers=headers, json={"phone": phone, "purpose": purpose, "code": code})
    assert r.status_code == 200, r.text
    return r.json()


def _alerts(outbox, phone):
    return [t for p, t in outbox if p == phone and "yeni bir cihazdan" in t]


def test_device_label_ignores_versions():
    assert devices.device_label(EDGE) == devices.device_label(EDGE_NEW) == "Edge, Windows"
    assert devices.device_label(CHROME_MAC) == "Chrome, Mac"
    assert devices.device_label(OKHTTP) == "Getaway uygulaması"
    assert devices.device_label(None) == devices.UNKNOWN == devices.device_label("   ")
    # Android Chrome, Linux masaüstünden ayrı bir cihazdır.
    android = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36"
    assert devices.device_label(android) == "Chrome, Android"
    assert devices.device_label(CHROME_MAC.replace("Macintosh; Intel Mac OS X 10_15_7", "X11; Linux x86_64")) == "Chrome, Linux"


def test_driver_web_session_is_14_days_and_mobile_30(client, db, sms_outbox):
    web = _login(client, sms_outbox, random_phone(), ua=EDGE + " web", app="web-driver")
    mobile = _login(client, sms_outbox, random_phone(), ua=OKHTTP + " mob", app="driver")
    now = datetime.now(timezone.utc)
    sessions = {s.device_info: s for s in db.scalars(
        select(AuthSession).where(AuthSession.device_info.in_([EDGE + " web", OKHTTP + " mob"])))}
    web_left = sessions[EDGE + " web"].expires_at - now
    mobile_left = sessions[OKHTTP + " mob"].expires_at - now
    assert timedelta(days=13, hours=23) < web_left <= timedelta(days=14)
    assert timedelta(days=29, hours=23) < mobile_left <= timedelta(days=30)
    assert web["access_token"] and mobile["access_token"]


def test_new_device_sms_only_for_known_account_on_unseen_device(client, db, sms_outbox):
    phone = random_phone()
    _login(client, sms_outbox, phone, ua=EDGE, app="web-driver")
    assert _alerts(sms_outbox, phone) == []            # ilk giriş: bildirim yok
    _login(client, sms_outbox, phone, ua=EDGE_NEW, app="web-driver")
    assert _alerts(sms_outbox, phone) == []            # aynı tarayıcı, yeni sürüm: yeni cihaz değil
    _login(client, sms_outbox, phone, ua=CHROME_MAC, app="web-driver")
    alerts = _alerts(sms_outbox, phone)
    assert len(alerts) == 1 and "Chrome, Mac" in alerts[0]
    assert not any(ch.isdigit() for ch in alerts[0])   # kod ya da numara taşımaz
    _login(client, sms_outbox, phone, ua=CHROME_MAC, app="web-driver")
    assert len(_alerts(sms_outbox, phone)) == 1        # artık tanınan cihaz
    _login(client, sms_outbox, phone, ua=OKHTTP, app="driver")
    assert len(_alerts(sms_outbox, phone)) == 2        # mobil uygulama da ayrı cihaz
    log = db.scalars(select(AuditLog).where(AuditLog.action == "auth.new_device_alert")).all()
    assert len(log) >= 2


def test_long_user_agent_is_not_a_new_device_every_login(client, db, sms_outbox):
    """255 karakteri aşan User-Agent kayıtta kırpılır; gelen başlık da aynı kırpmayla etiketlenmeli."""
    phone = random_phone()
    long_ua = "Mozilla/5.0 (Linux; Android 14; " + "x" * 260 + ") Chrome/131.0 Edg/131.0"
    _login(client, sms_outbox, phone, ua=long_ua, app="web-driver")
    _login(client, sms_outbox, phone, ua=long_ua, app="web-driver")
    _login(client, sms_outbox, phone, ua=long_ua, app="web-driver")
    assert _alerts(sms_outbox, phone) == []


def test_logout_all_releases_push_token(client, db, sms_outbox):
    from app.models import Driver, User
    from app.security.crypto import blind_index

    phone = random_phone()
    tokens = _login(client, sms_outbox, phone, ua=EDGE, app="web-driver")
    h = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert client.post(f"{API}/driver/register", headers=h, json={"full_name": "Push Testi"}).status_code == 201
    mine = db.scalar(select(Driver).join(User, User.id == Driver.user_id).where(User.phone_hash == blind_index(phone)))
    mine.push_token = "ExponentPushToken[" + "a" * 22 + "]"
    db.commit()
    assert client.post(f"{API}/auth/logout-all", headers=h).status_code == 204
    db.expire_all()
    assert db.get(Driver, mine.id).push_token is None


def test_customers_get_no_new_device_sms(client, db, sms_outbox):
    phone = random_phone()
    _login(client, sms_outbox, phone, ua=EDGE, purpose="customer")
    _login(client, sms_outbox, phone, ua=CHROME_MAC, purpose="customer")
    assert _alerts(sms_outbox, phone) == []


def test_sms_failure_does_not_block_login(client, db, sms_outbox, monkeypatch):
    phone = random_phone()
    _login(client, sms_outbox, phone, ua=EDGE, app="web-driver")
    r = client.post(f"{API}/auth/otp/request", headers={"user-agent": CHROME_MAC}, json={"phone": phone, "purpose": "driver"})
    assert r.status_code == 200
    code = next(text for p, text in reversed(sms_outbox) if p == phone).split(": ")[1][:6]

    import app.api.auth as api_auth

    class Broken:
        def send(self, to, text):
            raise RuntimeError("sağlayıcı kapalı")

    monkeypatch.setattr(api_auth, "get_sms_sender", lambda: Broken())
    r = client.post(f"{API}/auth/otp/verify", headers={"user-agent": CHROME_MAC},
                    json={"phone": phone, "purpose": "driver", "code": code})
    assert r.status_code == 200, r.text


def test_sessions_list_revoke_one_and_logout_all(client, db, sms_outbox):
    phone = random_phone()
    first = _login(client, sms_outbox, phone, ua=EDGE, app="web-driver")
    second = _login(client, sms_outbox, phone, ua=CHROME_MAC, app="web-driver")
    h1 = {"Authorization": f"Bearer {first['access_token']}"}
    h2 = {"Authorization": f"Bearer {second['access_token']}"}
    rows = client.get(f"{API}/auth/sessions", headers=h2).json()
    assert [r["device"] for r in rows] == ["Chrome, Mac", "Edge, Windows"]
    assert [r["current"] for r in rows] == [True, False]
    # Başkasının oturumu görülmez ve kapatılamaz.
    other = _login(client, sms_outbox, random_phone(), ua=EDGE, app="web-driver")
    ho = {"Authorization": f"Bearer {other['access_token']}"}
    assert client.delete(f"{API}/auth/sessions/{rows[1]['id']}", headers=ho).status_code == 404
    assert len(client.get(f"{API}/auth/sessions", headers=ho).json()) == 1
    # Tek oturumu kapat: o cihazın jetonu artık geçmez.
    assert client.delete(f"{API}/auth/sessions/{rows[1]['id']}", headers=h2).status_code == 204
    assert client.get(f"{API}/auth/me", headers=h1).status_code == 401
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": first["refresh_token"]}).status_code == 401
    assert client.delete(f"{API}/auth/sessions/{rows[1]['id']}", headers=h2).status_code == 404
    # Tüm cihazlardan çıkış: bu oturum da kapanır.
    _login(client, sms_outbox, phone, ua=OKHTTP, app="driver")
    assert client.post(f"{API}/auth/logout-all", headers=h2).status_code == 204
    assert client.get(f"{API}/auth/me", headers=h2).status_code == 401
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": second["refresh_token"]}).status_code == 401
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "auth.logout_all")) is not None


def test_staff_cannot_use_session_endpoints(client, db):
    staff = staff_headers(client, db, ["destek"])
    assert client.get(f"{API}/auth/sessions", headers=staff).status_code == 403
    assert client.post(f"{API}/auth/logout-all", headers=staff).status_code == 403
    assert client.get(f"{API}/auth/sessions").status_code == 401
