"""Canlı öncesi güvenlik taraması (2026-11-30) düzeltmeleri: SEC-AUTH-2..10, SEC-DATA-2/7."""

from __future__ import annotations

import io
import logging

import pytest
from PIL import Image
from sqlalchemy import select

from app.body_limit import is_upload_path
from app.errors import DomainError
from app.models import User
from app.providers.payments import PaytrProvider
from app.security.crypto import normalize_phone
from app.services import meeting
from tests.conftest import staff_headers
from tests.test_api_driver_admin import onboard_driver  # noqa: F401

API = "/api/v1"


def test_unicode_digits_rejected_in_codes_and_phone():
    # SEC-AUTH-5/6: Arap-Hint ve tam genişlikli rakamlar ASCII rakam sayılmaz.
    with pytest.raises(ValueError):
        normalize_phone("+90532123456７")
    with pytest.raises(ValueError):
        normalize_phone("+90٥٣٢123456")
    assert normalize_phone("+905321234567") == "+905321234567"


def test_unicode_otp_code_is_422_not_500(client):
    r = client.post(f"{API}/auth/otp/verify", json={"challenge_id": "00000000-0000-0000-0000-000000000000",
                                                     "code": "١٢٣٤٥٦"})
    assert r.status_code == 422


def test_paytr_callback_non_ascii_hash_is_invalid_not_error():
    p = PaytrProvider("1", "key", "salt", True, "https://x/ok", "https://x/fail")
    res = p.parse_callback({"merchant_oid": "GA1", "status": "success", "total_amount": "100", "hash": "ü"})
    assert res.signature_valid is False


def test_photo_upload_paths_are_body_limited():
    assert is_upload_path("/api/v1/driver/me/photo")
    assert is_upload_path("/api/v1/admin/meeting-guides/3/steps/0/photo")
    assert not is_upload_path("/api/v1/admin/meeting-guides/3/steps/0/photo/x")
    assert not is_upload_path("/api/v1/me/bookings")


@pytest.mark.parametrize("size", [(8000, 6000), (6000, 5000)])  # 48 MP ve 30 MP (> 25 MP fotoğraf sınırı)
def test_huge_pixel_image_rejected_before_decode(size):
    img = Image.new("1", size)  # küçük dosya, büyük çözünürlük
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    with pytest.raises(DomainError) as exc:
        meeting.clean_photo("image/png", buf.getvalue())
    assert exc.value.code in ("file_too_large", "invalid_file_type")


def test_unapproved_driver_vehicle_limit(client):
    from tests.conftest import otp_login, random_phone
    headers = otp_login(client, random_phone(), purpose="driver", country_code=None)
    assert client.post(f"{API}/driver/register", headers=headers, json={"full_name": "Ali Veli"}).status_code == 201
    codes = []
    for i in range(3):
        r = client.post(f"{API}/driver/vehicles", headers=headers, json={
            "plate": f"07 ZZ {1000 + int(random_phone()[-3:]) + i}", "vehicle_type_code": "minivan",
            "brand": "Mercedes", "model": "Vito", "capacity": 6})
        codes.append(r.status_code if r.status_code == 201 else r.json()["error"]["code"])
    assert codes[:2] == [201, 201] and codes[2] == "vehicle_limit"


def test_password_change_failures_are_counted(client, db):
    headers = staff_headers(client, db, ["operasyon"])
    me = client.get(f"{API}/auth/me", headers=headers).json()
    for _ in range(2):
        r = client.post(f"{API}/auth/staff/password", headers=headers,
                        json={"current_password": "yanlis parola 123", "new_password": "yeni guvenli parola"})
        assert r.json()["error"]["code"] == "wrong_password"
        # 401 değil: BFF 401'de jeton yenileyip tekrar dener (çift sayım) ve oturumu kapatırdı.
        assert r.status_code == 403
    db.expire_all()
    user = db.scalar(select(User).where(User.id == me["id"]))
    assert user.failed_login_count == 2
    from app.models import AuditLog
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "staff.password_change_failed",
                                               AuditLog.entity_id == str(user.id))) is not None
    # Oturum açık kalır.
    assert client.get(f"{API}/auth/me", headers=headers).status_code == 200


def test_audit_log_list_not_for_support_or_accounting(client, db):
    support = staff_headers(client, db, ["destek"])
    finance = staff_headers(client, db, ["muhasebe"])
    ops = staff_headers(client, db, ["operasyon"])
    assert client.get(f"{API}/admin/audit-logs", headers=support).status_code == 403
    assert client.get(f"{API}/admin/audit-logs", headers=finance).status_code == 403
    assert client.get(f"{API}/admin/audit-logs", headers=ops).status_code == 200


def test_trusted_proxies_too_broad_rejected():
    from pydantic import ValidationError

    from app.config import Settings
    with pytest.raises(ValidationError):
        Settings(env="test", trusted_proxies=["0.0.0.0/0"])
    with pytest.raises(ValidationError):
        Settings(env="test", trusted_proxies=["::/0"])
    with pytest.raises(ValidationError):
        Settings(env="test", trusted_proxies=["2001:db8::/32"])  # özel olmayan geniş IPv6
    with pytest.raises(ValidationError):
        Settings(env="test", trusted_proxies=["8.0.0.0/8"])
    for ok in (["172.16.0.0/12"], ["10.0.0.0/8"], ["203.0.113.0/24"], ["fd00:1::/64"]):
        assert Settings(env="test", trusted_proxies=ok).trusted_proxies == ok


def test_httpx_request_log_silenced():
    from app import logging_setup
    logging_setup._configured = False
    logging_setup.configure("text")
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING


def test_job_pool_distance_is_region_center_whole_km(client, db):
    from tests.conftest import booking_body, otp_login, pay, random_phone
    from tests.test_api_driver_admin import onboard_driver as onboard
    ops = staff_headers(client, db, ["operasyon"])
    driver, _ = onboard(client, ops)
    customer = otp_login(client, random_phone())
    code = client.post(f"{API}/me/bookings", headers=customer, json=booking_body(client, hours_ahead=30)).json()["booking_code"]
    pay(client, customer, code)
    jobs = client.get(f"{API}/driver/jobs", headers=driver, params={"lat": 36.95, "lng": 30.71}).json()
    job = next((j for j in jobs if j["booking_code"] == code), None)
    if job is not None and job["pickup_distance_km"] is not None:
        assert float(job["pickup_distance_km"]).is_integer()
