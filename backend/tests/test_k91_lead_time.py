"""K-91: mevzuat gereği anlık çağırma yok; rezervasyon alış saatinden en az 2 saat önce yapılır (tüm kanallarda)."""

from __future__ import annotations

from tests.conftest import booking_body, future, otp_login, passenger_list, random_phone, region_id, staff_headers

API = "/api/v1"


def _quote_body(client, hours_ahead: float) -> dict:
    return {
        "pickup": {"region_id": region_id(client, "ayt")},
        "dropoff": {"region_id": region_id(client, "kemer"), "address": "Otel Örnek, Kemer"},
        "vehicle_type_code": "minivan",
        "pickup_at": future(hours_ahead),
        "passenger_count": 2,
        "luggage_count": 2,
    }


def test_booking_rules_endpoint(client):
    r = client.get(f"{API}/booking-rules")
    assert r.status_code == 200
    assert r.json() == {"min_lead_hours": 2, "daily_min_lead_hours": 24, "instant_allowed": False}


def test_quote_rejected_inside_the_hour_with_details(client):
    r = client.post(f"{API}/quotes", json=_quote_body(client, 1.5))
    assert r.status_code == 400
    err = r.json()["error"]
    assert err["code"] == "lead_time_too_short"
    assert err["details"]["hours"] == 2 and err["details"]["earliest"]
    # Şimdi ve geçmişe yakın saat de aynı şekilde reddedilir (anlık çağırma yok).
    assert client.post(f"{API}/quotes", json=_quote_body(client, 0)).json()["error"]["code"] == "lead_time_too_short"
    assert client.post(f"{API}/quotes", json=_quote_body(client, 1.98)).status_code == 400


def test_quote_and_booking_accepted_just_over_the_hour(client):
    assert client.post(f"{API}/quotes", json=_quote_body(client, 2.05)).status_code == 200
    headers = otp_login(client, random_phone())
    body = booking_body(client, hours_ahead=2.1)
    r = client.post(f"{API}/me/bookings", json=body, headers=headers)
    assert r.status_code == 201, r.text


def test_instant_booking_type_is_not_allowed(client):
    headers = otp_login(client, random_phone())
    body = booking_body(client, booking_type="anlik")  # 72 saat sonra bile "anlık" tür reddedilir
    r = client.post(f"{API}/me/bookings", json=body, headers=headers)
    assert r.status_code == 400 and r.json()["error"]["code"] == "instant_not_allowed"
    assert r.json()["error"]["details"] == {"hours": 2}


def test_instant_booking_with_now_pickup_cannot_even_be_quoted(client):
    headers = otp_login(client, random_phone())
    body = _quote_body(client, 0)
    body.update(booking_type="anlik", expected_total="1", passenger_name="Anna Schmidt", accept_disclosure=True,
                accept_distance_sales=True, locale="de", passengers=passenger_list(body["passenger_count"]))
    r = client.post(f"{API}/me/bookings", json=body, headers=headers)
    assert r.status_code == 400 and r.json()["error"]["code"] == "lead_time_too_short"


def test_setting_cannot_go_below_the_legal_minimum(client, db):
    from app.services import system_settings

    admin = staff_headers(client, db, ["admin"])
    for bad in (0, -3, 100):
        r = client.put(f"{API}/admin/settings/scheduled_min_lead_hours", headers=admin, json={"value": bad})
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_setting_value", bad
    # Veritabanında 0 kalmış olsa bile geçerli süre 2 saatin altına inmez.
    assert client.put(f"{API}/admin/settings/scheduled_min_lead_hours", headers=admin, json={"value": 3}).status_code == 200
    assert client.get(f"{API}/booking-rules").json()["min_lead_hours"] == 3
    assert client.post(f"{API}/quotes", json=_quote_body(client, 2)).json()["error"]["details"]["hours"] == 3
    assert client.post(f"{API}/quotes", json=_quote_body(client, 3.1)).status_code == 200
    from app.models import SystemSetting
    from sqlalchemy import select

    row = db.scalar(select(SystemSetting).where(SystemSetting.key == "scheduled_min_lead_hours"))
    row.value = 0
    db.commit()
    try:
        assert client.get(f"{API}/booking-rules").json()["min_lead_hours"] == 2
        assert client.post(f"{API}/quotes", json=_quote_body(client, 1.9)).status_code == 400
    finally:
        row.value = 2
        db.commit()
        assert system_settings.get(db, "scheduled_min_lead_hours") == 2


def test_admin_quote_and_manual_booking_follow_the_same_rule(client, db):
    ops = staff_headers(client, db, ["operasyon"])
    body = _quote_body(client, 1.5)
    r = client.post(f"{API}/admin/quotes", headers=ops, json=body)
    assert r.status_code == 400 and r.json()["error"]["code"] == "lead_time_too_short"
    body = _quote_body(client, 2.2)
    assert client.post(f"{API}/admin/quotes", headers=ops, json=body).status_code == 200
