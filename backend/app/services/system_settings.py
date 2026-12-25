"""Admin panelinden değiştirilebilen çalışma zamanı ayarları (system_settings tablosu)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SystemSetting
from app.models.enums import DocumentType
from app.services import audit

DEFAULTS: dict[str, Any] = {
    # Rezervasyon alış saatinden en az kaç saat önce yapılır. K-91: mevzuat gereği anlık çağırma yoktur; en az 2 saat (K-94)
    # (services/booking_rules.py yasal alt sınırı uygular, ayar yalnızca daha uzun bir süre belirleyebilir).
    "scheduled_min_lead_hours": 2,
    # K-94: U-ETDS sefer bildirimi alış saatinden kaç dakika önce gönderilir (sürücü atandıktan sonra).
    "uetds_submit_before_minutes": 120,
    # K-94: alışa bu kadar saat kala hâlâ sürücüsü atanmamış rezervasyon için operasyona alarm.
    "unassigned_alarm_hours": 3,
    # K-101: şoförü olmayan iş için ilk (erken) alarm; ikincisi `unassigned_alarm_hours`.
    "unassigned_early_alarm_hours": 12,
    # K-101 gecikme: alışa bu kadar dakika kala yola çıkmamış şoföre hatırlatma, sonra personele alarm.
    "depart_reminder_minutes": 90,
    "depart_alarm_minutes": 45,
    # K-101 bitirilmeyen yolculuk: tahmini varıştan sonra şoföre hatırlatma ve personele alarm (dakika).
    "finish_reminder_minutes": 30,
    "finish_alarm_minutes": 120,
    # K-101: alışa bundan fazla varsa şoför işi kendisi bırakır; azsa personele istek gider.
    "driver_free_release_hours": 24,
    # K-101: gece (23:00-07:00) yalnızca alışı bu kadar saat içinde olan yeni iş bildirilir.
    "new_job_urgent_hours": 12,
    # K-29: günlük kiralama ilk günün başlangıcından en az kaç saat önce alınır (sürücü planlaması için).
    "daily_min_lead_hours": 24,
    # K-79: günlük kiralama gününden önce ve sonra sürücünün başka işe başlamadan dinlenme süresi (saat).
    # Aynı rezervasyonun ardışık günleri arasında uygulanmaz. Operasyonla teyit edilecek.
    "daily_rest_hours": 9,
    # BIZ-04 (K-81): admin fiyat ezmesi sistem fiyatının yüzde kaçı ile yüzde kaçı arasında olabilir.
    # Sınır dışı tutarı yalnızca admin rolü girebilir.
    "price_override_min_percent": 50,
    "price_override_max_percent": 150,
    # K-104: Standart ve Plus paketi. Kapalıysa tek fiyat (tamamı kartla) sunulur.
    "payment_packages_enabled": True,
    # K-98 kuponları: yüzde (0 kapatır) ve dönüş kuponunun ödeme sonrası gecikmesi.
    "return_coupon_percent": 5,
    "return_coupon_delay_hours": 3,
    "apology_coupon_percent": 5,
    # K-99 boş dönüş: açık mı, yeni alışın bırakışa uzaklığı, varıştan sonraki süre aralığı, eve yakınlık, şoför payı.
    "empty_leg_enabled": True,
    "empty_leg_radius_km": 15,
    "empty_leg_min_minutes": 30,
    "empty_leg_max_minutes": 120,
    "empty_leg_home_km": 30,
    "empty_leg_share_percent": 50,
    # Ödenmeyen rezervasyon kaç dakika sonra iptal edilir.
    "pending_payment_minutes": 30,
    "try_rounding_step": 5,
    "kvkk_disclosure_version": "1.1",
    "distance_sales_version": "1.1",
    # K-78: sürücü detayları ve araç detayları (admin ayarlardan değiştirebilir).
    "required_driver_documents": [
        DocumentType.PERSONAL_ID.value,
        DocumentType.DRIVER_LICENSE.value,
        DocumentType.CRIMINAL_RECORD.value,
        DocumentType.D2_PERMIT.value,
        DocumentType.TURSAB.value,
    ],
    "required_vehicle_documents": [
        DocumentType.VEHICLE_PHOTO_EXTERIOR.value,
        DocumentType.VEHICLE_PHOTO_FRONT.value,
        DocumentType.VEHICLE_PHOTO_REAR.value,
        DocumentType.VEHICLE_PHOTO_TRUNK.value,
        DocumentType.VEHICLE_REGISTRATION.value,
        DocumentType.VEHICLE_INSPECTION.value,
        DocumentType.VEHICLE_INSURANCE.value,
    ],
    "document_expiry_warning_days": 30,
    # K-92 destek hatları (uluslararası biçim, ör. +905321234567). Boşsa o kanal hiçbir yerde gösterilmez.
    # Müşteri hattı: web, müşteri uygulaması ve müşteri bildirimleri. Operasyon hattı: sürücü uygulaması ve paneli.
    "support_phone": "",
    "support_whatsapp": "",
    # Çalışma saatleri (ör. "08:00-24:00"); boşsa 7/24 gösterilir.
    "support_hours": "",
    "driver_ops_phone": "",
    "driver_ops_whatsapp": "",
}

SUPPORT_PHONE_KEYS = ("support_phone", "support_whatsapp", "driver_ops_phone", "driver_ops_whatsapp")


def get(db: Session, key: str) -> Any:
    row = db.scalar(select(SystemSetting).where(SystemSetting.key == key))
    if row is not None:
        return row.value
    if key in DEFAULTS:
        return DEFAULTS[key]
    raise KeyError(key)


def all_settings(db: Session) -> dict[str, Any]:
    values = dict(DEFAULTS)
    for row in db.scalars(select(SystemSetting)):
        values[row.key] = row.value
    return values


def put(db: Session, key: str, value: Any, actor_id: uuid.UUID, ip: str | None) -> None:
    if key not in DEFAULTS:
        raise KeyError(key)
    row = db.scalar(select(SystemSetting).where(SystemSetting.key == key))
    old = row.value if row else DEFAULTS[key]
    if row is None:
        row = SystemSetting(key=key)
        db.add(row)
    row.value = value
    row.updated_by = actor_id
    audit.record(
        db,
        actor_id=actor_id,
        action="system_setting.update",
        entity_type="system_setting",
        entity_id=key,
        changes={"old": old, "new": value},
        ip=ip,
    )
