"""SEC-DATA-5 / K-87: KVKK erişim talebi için müşteri veri dökümü (yalnızca admin, denetim kaydı)."""

import json
import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.models import AuditLog, Customer, User
from app.security.crypto import blind_index
from tests.conftest import booking_body, otp_login, staff_headers

API = "/api/v1"


def _customer(client, db):
    phone = f"+49151{uuid.uuid4().int % 10**8:08d}"
    headers = otp_login(client, phone)
    r = client.post(f"{API}/me/bookings", headers=headers, json={**booking_body(client), "passenger_name": "Erika Muster",
                                                                   "note": "Otel lobisinde"})
    assert r.status_code in (200, 201), r.text
    c = db.scalar(select(Customer).join(User, User.id == Customer.user_id).where(User.phone_hash == blind_index(phone)))
    return phone, c, r.json()["booking_code"]


def test_admin_exports_customer_data(client, db):
    phone, c, code = _customer(client, db)
    admin = staff_headers(client, db, ["admin"])
    r = client.get(f"{API}/admin/customers/{c.id}/export", headers=admin)
    assert r.status_code == 200, r.text
    assert "attachment" in r.headers["content-disposition"]
    assert r.headers["cache-control"] == "no-store"
    data = json.loads(r.content)
    assert data["account"]["phone"] == phone  # maskesiz: müşterinin kendi verisi
    b = next(b for b in data["bookings"] if b["booking_code"] == code)
    assert b["passenger_name"] == "Erika Muster" and b["note"] == "Otel lobisinde"
    assert b["legs"] and b["legs"][0]["dropoff_address"] == "Otel Örnek, Kemer"
    assert data["purposes"] and data["recipients"]
    # İç bilgiler girmez.
    text = r.content.decode()
    for secret in ("refresh_token_hash", "password_hash", "push_token\"", "share_token", "merchant_oid", "driver_id"):
        assert secret not in text
    db.expire_all()
    assert db.scalar(select(AuditLog).where(AuditLog.action == "customer.export", AuditLog.entity_id == str(c.id)))


def test_export_contains_only_own_data_and_refuses_deleted(client, db):
    _, c, code = _customer(client, db)
    _, other, other_code = _customer(client, db)
    admin = staff_headers(client, db, ["admin"])
    r = client.get(f"{API}/admin/customers/{c.id}/export", headers=admin,
                   params={"data_request_id": str(uuid.uuid4())})
    text = r.content.decode()
    assert code in text and other_code not in text and str(other.id) not in text
    assert str(c.id) not in text  # iç kimlik girmez
    assert "trip_events" in json.loads(text) and "app_activity" in json.loads(text)
    db.expire_all()
    log = db.scalar(select(AuditLog).where(AuditLog.action == "customer.export", AuditLog.entity_id == str(c.id)))
    assert log.changes and "data_request_id" in log.changes

    # Silinmiş (anonim) müşteri: talep edeni doğrulayacak bilgi kalmadığından döküm verilmez.
    db.refresh(other)
    other.deleted_at = datetime.now(timezone.utc)
    db.commit()
    r =client.get(f"{API}/admin/customers/{other.id}/export", headers=admin)
    assert r.status_code == 409 and r.json()["error"]["code"] == "customer_deleted"


def test_export_admin_only(client, db):
    _, c, _ = _customer(client, db)
    for role in ("operasyon", "destek", "muhasebe"):
        assert client.get(f"{API}/admin/customers/{c.id}/export", headers=staff_headers(client, db, [role])).status_code == 403
    assert client.get(f"{API}/admin/customers/{uuid.uuid4()}/export",
                      headers=staff_headers(client, db, ["admin"])).status_code == 404
