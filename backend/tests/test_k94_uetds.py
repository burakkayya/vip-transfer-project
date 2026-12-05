"""K-94: U-ETDS bildirimi için rezervasyon ön süresi 2 saat; ilgili ayarlar."""

from __future__ import annotations

from sqlalchemy import select

from app.models import SystemSetting
from app.services import booking_rules, system_settings
from tests.conftest import staff_headers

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
