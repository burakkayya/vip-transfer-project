"""SEC-WEB-1: admin panelinden açılan personel geçici parolasını değiştirmeden personel uçlarını kullanamaz."""

import uuid

import pyotp

from tests.conftest import staff_headers

API = "/api/v1"
TEMP = "gecici parola 2026!"
NEW = "yeni kendi parolam 2026"


def _login(client, email: str, password: str, secret: str | None = None) -> tuple[dict, str]:
    r = client.post(f"{API}/auth/staff/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    step = r.json()
    if secret is None:
        secret = pyotp.parse_uri(step["provisioning_uri"]).secret
    r = client.post(f"{API}/auth/staff/2fa", json={"mfa_token": step["mfa_token"], "code": pyotp.TOTP(secret).now()})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, secret


def test_new_staff_must_change_temporary_password(client, db):
    admin = staff_headers(client, db, ["admin"])
    email = f"yeni-{uuid.uuid4().hex[:8]}@getawaytransfers.com"
    r = client.post(f"{API}/admin/users", headers=admin, json={"email": email, "password": TEMP, "roles": ["operasyon"]})
    assert r.status_code == 201, r.text
    assert r.json()["must_change_password"] is True

    headers, secret = _login(client, email, TEMP)
    me = client.get(f"{API}/auth/me", headers=headers).json()
    assert me["password_change_required"] is True
    # Personel uçları kapalı.
    r = client.get(f"{API}/admin/bookings", headers=headers)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "password_change_required"

    # Belge listesi gibi başka uç türleri de kapalı; oturum bilgisi açık.
    assert client.get(f"{API}/admin/documents", headers=headers).json()["error"]["code"] == "password_change_required"

    # Yanlış geçici parola ve aynı parola anlamlı kodla döner (panel buna göre ileti gösterir).
    r = client.post(f"{API}/auth/staff/password", headers=headers,
                    json={"current_password": "yanlis parola 123", "new_password": NEW})
    assert r.status_code == 403 and r.json()["error"]["code"] == "wrong_password"
    r = client.post(f"{API}/auth/staff/password", headers=headers,
                    json={"current_password": TEMP, "new_password": TEMP})
    assert r.status_code == 403 and r.json()["error"]["code"] == "same_password"

    r = client.post(f"{API}/auth/staff/password", headers=headers,
                    json={"current_password": TEMP, "new_password": NEW})
    assert r.status_code == 204, r.text
    assert client.get(f"{API}/auth/me", headers=headers).json()["password_change_required"] is False
    assert client.get(f"{API}/admin/bookings", headers=headers).status_code == 200


def test_logout_works_while_password_change_required(client, db):
    admin = staff_headers(client, db, ["admin"])
    email = f"yeni-{uuid.uuid4().hex[:8]}@getawaytransfers.com"
    client.post(f"{API}/admin/users", headers=admin, json={"email": email, "password": TEMP, "roles": ["destek"]})
    headers, _ = _login(client, email, TEMP)
    assert client.post(f"{API}/auth/logout", headers=headers).status_code in (200, 204)
    assert client.get(f"{API}/auth/me", headers=headers).status_code == 401


def test_existing_and_cli_staff_not_forced(client, db):
    # create_staff_user varsayılanı (CLI create-admin, seed): kişi parolasını kendisi belirlediği için zorunluluk yok.
    headers = staff_headers(client, db, ["operasyon"])
    assert client.get(f"{API}/auth/me", headers=headers).json()["password_change_required"] is False
    assert client.get(f"{API}/admin/bookings", headers=headers).status_code == 200
