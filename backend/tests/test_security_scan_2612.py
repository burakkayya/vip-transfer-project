"""Güvenlik taraması 2026-12-26 (K-106): yenileme jetonu ailesi, geçici parola süresi, biten yolculukta yolcu verisi,
rezervasyon görüntüleme denetimi."""

import uuid
from datetime import datetime, timedelta, timezone

import pyotp
import pytest
from sqlalchemy import func, select

from app import retention
from app.errors import NotFound
from app.models import AuditLog, AuthSession, Booking, TripMessage, User
from app.models.enums import LegStatus
from app.providers import places
from app.security import tokens
from app.security.crypto import blind_index
from app.services import auth
from tests.conftest import otp_login, pay, random_phone, staff_headers
from tests.test_api_driver_admin import onboard_driver, ops  # noqa: F401 - fikstür
from tests.test_k96_partners import admin, hotel  # noqa: F401 - fikstür
from tests.test_trips import _paid_booking

API = "/api/v1"
TEMP = "gecici parola 2026!"
NEW = "yeni kendi parolam 2026"


# --- SEC-AUTH-9: yenileme jetonu ---------------------------------------------------


def _customer_tokens(client) -> dict:
    from tests.test_auth_phase1 import _customer_tokens as make

    return make(client)


def _refresh(client, rt):
    return client.post(f"{API}/auth/refresh", json={"refresh_token": rt})


@pytest.fixture
def no_grace(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "refresh_reuse_grace_seconds", 0)


def test_refresh_token_older_than_one_generation_revokes_family(client, db, no_grace):
    """Jetonu çalan kişi iki kez yenilese bile asıl cihazın eski jetonu gelince oturum kapanır."""
    t0 = _customer_tokens(client)
    t1 = _refresh(client, t0["refresh_token"]).json()
    t2 = _refresh(client, t1["refresh_token"]).json()
    assert _refresh(client, t0["refresh_token"]).status_code == 401
    assert _refresh(client, t2["refresh_token"]).status_code == 401


def test_forged_refresh_token_with_known_session_id_revokes_nothing(client, db, no_grace):
    """Oturum kimliğini bilen biri uydurma jetonla başkasının oturumunu kapatamaz."""
    t0 = _customer_tokens(client)
    sess = db.scalar(select(AuthSession).where(
        AuthSession.refresh_token_hash == tokens.hash_refresh_token(t0["refresh_token"])))
    assert t0["refresh_token"].startswith(sess.id.hex)
    forged = sess.id.hex + "A" * (len(t0["refresh_token"]) - 32)
    assert _refresh(client, forged).status_code == 401
    assert _refresh(client, t0["refresh_token"]).status_code == 200


def test_old_format_refresh_token_still_works(client, db):
    """Yayın anında açık oturumlar düşmez (jeton özetiyle bulunur)."""
    t0 = _customer_tokens(client)
    sess = db.scalar(select(AuthSession).where(
        AuthSession.refresh_token_hash == tokens.hash_refresh_token(t0["refresh_token"])))
    sess.refresh_token_hash = tokens.hash_refresh_token("e" * 64)
    db.commit()
    assert _refresh(client, "e" * 64).status_code == 200


# --- SEC-WEB-1: geçici parolanın süresi --------------------------------------------


def _expire(db, email: str) -> None:
    user = db.scalar(select(User).where(User.email_hash == blind_index(email)))
    assert user.temp_password_expires_at > datetime.now(timezone.utc) + timedelta(days=6)
    user.temp_password_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()


def test_staff_temporary_password_expires_and_admin_gives_a_new_one(client, db, admin):  # noqa: F811
    email = f"gecici-{uuid.uuid4().hex[:8]}@getawaytransfers.com"
    made = client.post(f"{API}/admin/users", headers=admin,
                       json={"email": email, "password": TEMP, "roles": ["operasyon"]}).json()
    _expire(db, email)
    r = client.post(f"{API}/auth/staff/login", json={"email": email, "password": TEMP})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "temp_password_expired"
    # Yanlış parolada hesabın durumu söylenmez.
    r = client.post(f"{API}/auth/staff/login", json={"email": email, "password": "yanlis parola 123"})
    assert r.json()["error"]["code"] == "unauthorized"

    # Eski parolayı deneyip kilitlenen kişi yeni parolayla beklemeden girer.
    for _ in range(12):
        client.post(f"{API}/auth/staff/login", json={"email": email, "password": "yanlis parola 123"})
    assert auth._ip_locked(uuid.UUID(made["id"]), "testclient")
    r = client.post(f"{API}/admin/users/{made['id']}/password", headers=admin, json={"password": NEW})
    assert r.status_code == 204, r.text
    r = client.post(f"{API}/auth/staff/login", json={"email": email, "password": NEW})
    assert r.status_code == 200, r.text
    secret = pyotp.parse_uri(r.json()["provisioning_uri"]).secret
    r = client.post(f"{API}/auth/staff/2fa",
                    json={"mfa_token": r.json()["mfa_token"], "code": pyotp.TOTP(secret).now()})
    own = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get(f"{API}/auth/me", headers=own).json()["password_change_required"] is True
    r = client.post(f"{API}/auth/staff/password", headers=own,
                    json={"current_password": NEW, "new_password": "ucuncu kendi parolam 26"})
    assert r.status_code == 204, r.text
    db.expire_all()
    assert db.scalar(select(User).where(User.email_hash == blind_index(email))).temp_password_expires_at is None


def test_staff_password_reset_is_admin_only_and_not_for_self(client, db, admin):  # noqa: F811
    me = client.get(f"{API}/auth/me", headers=admin).json()
    uid = me.get("id") or me.get("user_id")
    assert client.post(f"{API}/admin/users/{uid}/password", headers=admin, json={"password": NEW}).status_code == 409
    ops_h = staff_headers(client, db, ["operasyon"])
    assert client.post(f"{API}/admin/users/{uid}/password", headers=ops_h, json={"password": NEW}).status_code == 403


def test_hotel_temporary_password_expires(client, db, admin, hotel):  # noqa: F811
    partner_id = client.get(f"{API}/admin/partners", headers=admin).json()[0]["id"]
    email = f"resepsiyon-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post(f"{API}/admin/partners/{partner_id}/users", headers=admin,
                    json={"full_name": "Resepsiyon Test", "email": email, "password": TEMP, "role": "reception"})
    assert r.status_code == 201, r.text
    _expire(db, email)
    r = client.post(f"{API}/auth/partner/login", json={"email": email, "password": TEMP})
    assert r.status_code == 401 and r.json()["error"]["code"] == "temp_password_expired"


def test_closed_session_record_is_deleted_90_days_after_closing(client, db):
    otp_login(client, random_phone())
    s = db.scalar(select(AuthSession).order_by(AuthSession.created_at.desc()))
    sid, now = s.id, datetime.now(timezone.utc)
    s.revoked_at, s.expires_at = now - timedelta(days=89), now - timedelta(days=60)
    db.commit()
    retention.purge(db, now)
    db.commit()
    assert db.scalar(select(AuthSession.id).where(AuthSession.id == sid)) == sid
    db.get(AuthSession, sid).revoked_at = now - timedelta(days=91)
    db.commit()
    retention.purge(db, now)
    db.commit()
    assert db.scalar(select(AuthSession.id).where(AuthSession.id == sid)) is None


# --- PRIV-06: biten yolculukta yolcu verisi ----------------------------------------


@pytest.mark.parametrize(("status", "ago_hours", "hidden"), [
    (LegStatus.COMPLETED, 3, False), (LegStatus.COMPLETED, 60, True), (LegStatus.CANCELLED, 1, True),
])
def test_driver_loses_passenger_details_after_the_trip(client, db, ops, status, ago_hours, hidden):  # noqa: F811
    driver, _ = onboard_driver(client, ops, online=False)
    _, code = _paid_booking(client)
    leg = db.scalar(select(Booking).where(Booking.booking_code == code)).legs[0]
    r = client.post(f"{API}/driver/jobs/{leg.id}/accept", headers=driver)
    assert r.status_code == 200, r.text
    full = r.json()
    assert full["dropoff_address"] and "***" not in full["passenger_name"]
    db.expire_all()
    leg = db.scalar(select(Booking).where(Booking.booking_code == code)).legs[0]
    leg.booking.note = "Kapı kodu 1234"
    leg.status, leg.pickup_at = status, datetime.now(timezone.utc) - timedelta(hours=ago_hours)
    db.add(TripMessage(booking_leg_id=leg.id, sender="customer", body="Oda 512", driver_id=leg.driver_id))
    db.commit()

    chat = client.get(f"{API}/driver/trips/{leg.id}/messages", headers=driver).json()
    assert [m["body"] for m in chat["messages"]] == ([] if hidden else ["Oda 512"])
    assert chat["other_name"].endswith("***") is hidden
    one = client.get(f"{API}/driver/trips/{leg.id}", headers=driver).json()
    past = next(t for t in client.get(f"{API}/driver/trips", headers=driver, params={"include_past": True}).json()
                if t["booking_code"] == code)
    for t in (one, past):
        if hidden:
            assert t["passenger_name"].endswith("***")
            assert t["pickup_address"] is None and t["dropoff_address"] is None and t["customer_note"] is None
            assert t["route_polyline"] is None and t["flight_no"] is None
            assert float(t["pickup_lat"]) == float(leg.pickup_region.latitude)
            assert float(t["dropoff_lat"]) == float(leg.dropoff_region.latitude)
            assert t["driver_amount"] == full["driver_amount"]
        else:
            assert t["passenger_name"] == full["passenger_name"] and t["dropoff_address"] == full["dropoff_address"]


# --- PRIV-07: rezervasyon detayını kim açtı ----------------------------------------


def test_opening_booking_detail_is_audited(client, db):
    _, code = _paid_booking(client)
    b = db.scalar(select(Booking).where(Booking.booking_code == code))
    support = staff_headers(client, db, ["destek"])

    def views() -> int:
        return db.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "booking.view", AuditLog.entity_id == str(b.id)))

    assert client.get(f"{API}/admin/bookings/{b.id}", headers=support).status_code == 200
    db.expire_all()
    assert views() == 1
    # Sayfa yenilemesi kaydı şişirmez: aynı kişi, aynı rezervasyon saatte bir kez yazılır.
    assert client.get(f"{API}/admin/bookings/{b.id}", headers=support).status_code == 200
    db.expire_all()
    assert views() == 1


# --- Adres kimliği Google isteğinin yolunu değiştiremez ------------------------------


@pytest.mark.parametrize("bad", ["../places:searchText", "abc?fields=x", "abc#x", "a/b", "a%2Fb", ""])
def test_malformed_place_id_never_reaches_google(monkeypatch, bad):
    monkeypatch.setattr(places.httpx, "get", lambda *a, **k: pytest.fail("istek gitti"))
    with pytest.raises(NotFound):
        places.GooglePlaces(api_key="test").details(bad, "s", "tr")
