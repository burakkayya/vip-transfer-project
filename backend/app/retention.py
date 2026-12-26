"""K-83: kişisel veri saklama süreleri (KVKK m.4, GDPR m.5: amaçla sınırlı ve gerektiği kadar).

Tek kaynak budur; `docs/yasal_ve_guvenlik.md` tablosu bununla aynı tutulur. Süreler taslaktır, hukukçu teyidi
bekler. Diğer modüllerdeki mevcut süreler (uçuş K-31, sohbet K-50, SMS kodu) burada yalnızca listelenir; kendi
görevleri onları uygular.

`purge()` günlük çalışır. Değiştirilemez tablolarda (audit_logs, booking_activities) silme ve konum boşaltma
sahip rolüne ait `retention_purge_protected` fonksiyonuyla yapılır (SECURITY DEFINER, en kısa süreleri kendisi
uygular; migration 0024). Uygulama rolünün bu tablolarda UPDATE/DELETE yetkisi yoktur (DB-01).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, func, text, update
from sqlalchemy.orm import Session

from app.models import AuthSession, CallSession, Incident, IncidentOccurrence, OutboundMessage, TripEvent

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Rule:
    data: str
    days: int | None  # None: başka bir olaya bağlı (ör. yolculuğun bitişi)
    action: str
    basis: str
    implemented_by: str


POLICY: tuple[Rule, ...] = (
    Rule("Yolculuk geçmişi (booking_activities)", 730, "silinir", "uyuşmazlık ve şikâyet incelemesi",
         "retention.purge"),
    Rule("Olay anındaki konum (booking_activities, trip_events)", 180, "konum boşaltılır",
         "kanıtlı bekleme ve şikâyet; sonrasında gereksiz", "retention.purge"),
    Rule("Denetim kaydı (audit_logs)", 730, "silinir", "5651 erişim kaydı ve güvenlik incelemesi",
         "retention.purge"),
    Rule("Olay tekrarları (incident_occurrences)", 180, "silinir", "teşhis", "retention.purge"),
    Rule("Olay (incidents)", 365, "silinir (son görülmeden; açık olay dahil)", "teşhis ve tekrar analizi",
         "retention.purge"),
    Rule("Biten oturumlar (sessions, IP içerir)", 90, "silinir (bitişten)", "güvenlik incelemesi",
         "retention.purge"),
    Rule("Uçuş bilgisi", None, "yolculuk bitince silinir; yolcu gelmediyse itiraz için 7 gün", "K-31", "jobs.purge_flight_data"),
    Rule("Yolcu kimlikleri (U-ETDS)", None, "yolculuktan 24 saat sonra silinir", "K-94; süre hukukçu teyidinde",
         "jobs.purge_passenger_identities"),
    Rule("U-ETDS bildirim hata iletisi (uetds_submissions.last_error)", None,
         "yolcu kimlikleriyle birlikte boşaltılır", "bakanlık iletisi yolcu adı içerebilir (K-94)",
         "jobs.purge_passenger_identities"),
    Rule("Sürücü T.C. kimlik numarası (drivers.national_id, şifreli)", None,
         "sürücü kaydı süresince saklanır; kayıt silinince silinir", "U-ETDS personel bildirimi (K-94)",
         "sürücü kaydı"),
    Rule("Sohbet mesajları", 30, "silinir (yolculuktan)", "K-50", "jobs.purge_trip_messages"),
    Rule("Şoförün sorun bildirimi (trip_issues: şifreli not, konum)", 30, "not ve konum boşaltılır",
         "yolculuğun sürdürülmesi ve şikâyet incelemesi (K-101)", "jobs.purge_trip_messages"),
    Rule("Yolda şoför değişiminin yeri (booking_legs.relay_lat/lng)", 30, "konum boşaltılır (yolculuktan)",
         "yolculuğun sürdürülmesi (K-101)", "jobs.purge_trip_messages"),
    Rule("Şoförün boş dönüş onayı (empty_leg_optins, yaşadığı ilçe)", 30,
         "silinir (yolculuktan); onay geri çekilince hemen silinir, son seçilen ilçe de (drivers.home_region_id)",
         "açık rıza (K-99)", "jobs.purge_trip_messages, empty_legs.withdraw"),
    Rule("SMS doğrulama kodları", 1, "silinir", "kimlik doğrulama", "jobs.purge_otp_challenges"),
    Rule("Müşteri WhatsApp/SMS bildirim kaydı (outbound_messages, şifreli metin)", 30, "silinir",
         "teslim takibi ve SMS yedeği (K-92)", "retention.purge"),
    Rule("Maskeli arama kaydı (call_sessions, numarasız)", 180, "silinir",
         "kötüye kullanım ve şikâyet incelemesi (K-92)", "retention.purge"),
    Rule("Rezervasyon, ödeme ve fatura", 3650, "saklanır; silme talebinde kişisel alanlar anonimleşir (K-70)",
         "VUK 253, TTK 82", "privacy.anonymize_customer"),
)


def _days(name: str) -> int:
    for rule in POLICY:
        if rule.data.startswith(name):
            assert rule.days is not None
            return rule.days
    raise KeyError(name)


ACTIVITY_DAYS = _days("Yolculuk geçmişi")
LOCATION_DAYS = _days("Olay anındaki konum")
AUDIT_DAYS = _days("Denetim kaydı")
OCCURRENCE_DAYS = _days("Olay tekrarları")
INCIDENT_DAYS = _days("Olay (incidents)")
SESSION_DAYS = _days("Biten oturumlar")
OUTBOUND_DAYS = _days("Müşteri WhatsApp/SMS")
CALL_DAYS = _days("Maskeli arama")


def purge(db: Session, now: datetime) -> int:
    """Süresi dolan kayıtları siler ya da konumu boşaltır; etkilenen satır toplamını döner."""
    # Değiştirilemez tablolar (geçmiş, denetim kaydı) yalnızca sahip rolüne ait fonksiyonla silinir (migration 0024);
    # uygulama rolünün bu tablolarda UPDATE/DELETE yetkisi yoktur (DB-01).
    protected = db.execute(text("SELECT * FROM retention_purge_protected(:a, :l, :au)"), {
        "a": now - timedelta(days=ACTIVITY_DAYS), "l": now - timedelta(days=LOCATION_DAYS),
        "au": now - timedelta(days=AUDIT_DAYS)}).one()
    counts = {
        "booking_activities": protected.activities,
        "activity_location": protected.activity_locations,
        "trip_event_location": db.execute(update(TripEvent).where(
            TripEvent.latitude.is_not(None),
            TripEvent.occurred_at < now - timedelta(days=LOCATION_DAYS)).values(latitude=None, longitude=None)
        ).rowcount,
        "audit_logs": protected.audits,
        "incident_occurrences": db.execute(delete(IncidentOccurrence).where(
            IncidentOccurrence.occurred_at < now - timedelta(days=OCCURRENCE_DAYS))).rowcount,
        "incidents": db.execute(delete(Incident).where(
            Incident.last_seen_at < now - timedelta(days=INCIDENT_DAYS))).rowcount,
        "sessions": db.execute(delete(AuthSession).where(
            func.coalesce(AuthSession.revoked_at, AuthSession.expires_at) < now - timedelta(days=SESSION_DAYS))).rowcount,
        "outbound_messages": db.execute(delete(OutboundMessage).where(
            OutboundMessage.created_at < now - timedelta(days=OUTBOUND_DAYS))).rowcount,
        "call_sessions": db.execute(delete(CallSession).where(
            CallSession.created_at < now - timedelta(days=CALL_DAYS))).rowcount,
    }
    total = sum(counts.values())
    if total:
        log.info("saklama süresi dolan kayıtlar: %s", {k: v for k, v in counts.items() if v})
    return total
