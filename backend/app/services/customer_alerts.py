"""K-92: uygulaması olmayan müşteriye yolculuk bildirimi (WhatsApp, teslim edilemezse SMS).

K-102: uygulaması olan müşteriye önce push gider ve ileti `push_wait` olarak bekletilir. Uygulama bildirimi
gösterdiğini `push_ack_minutes` içinde onaylarsa (`POST /me/updates/ack`) satır silinir; onaylamazsa ya da push
gönderilemezse aynı içerik aşağıdaki sırayla gider (telefon çevrimdışı ya da bildirimler kapalı olabilir).

Web'den rezervasyon yapıp uygulamayı indirmeyen müşterinin push jetonu yoktur; yolculuk bildirimleri (K-51) ona
ulaşmaz. Karşılama için kritik bildirimler (sürücü belli oldu, sürücü kartı, yola çıktı, geldi, buluşma rehberi,
rötar, sizi bulamadık, sürücü yazdı) bu müşteriye:

1. WhatsApp şablon iletisi olarak gider (Netgsm, Meta onaylı `gt_<kod>` şablonu, müşterinin dili; dil onaylı
   değilse İngilizce). Gönderim reddedilirse aynı içerik hemen SMS ile gider.
2. WhatsApp iletisi `whatsapp_sms_fallback_minutes` içinde "teslim edildi" olmazsa ya da "teslim edilemedi"
   bildirimi gelirse aynı içerik bir kez SMS ile gider (yolcu veri dolaşımı kapalı inmiş olabilir).
3. WhatsApp kapalıysa (`whatsapp_provider=off`) doğrudan SMS gider.

Gönderim veritabanı işlemi içinde **yapılmaz** (K-56 ile aynı ilke): `deliver` iletiyi `queued` olarak yazar ve
oturuma not eder; işlem commit edilince arka plan iş parçacığında gönderilir, geri alınırsa hiç gitmez. İş parçacığı
kaybolursa (süreç yeniden başladı) dakikalık iş kuyruktaki iletiyi gönderir.

"Uygulaması yok" ölçütü push jetonunun olmamasıdır: iOS'ta push açılana kadar (K-56) ve çıkış yapılan cihazda da
jeton yoktur; bu müşteriler uygulama içi akışa ek olarak WhatsApp/SMS de alır (karşılamada fazladan bilgi zarar
vermez). İleti metninde telefon, adres ve ödeme bilgisi olmaz; rezervasyon bağlantısı giriş ister (K-16).
"""

from __future__ import annotations

import hmac
import json
import logging
import re
import uuid
from concurrent.futures import Future, ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, event, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import BookingLeg, Customer, OutboundMessage
from app.providers import whatsapp as wa
from app.providers.sms import get_sms_sender
from app.security.crypto import blind_index, normalize_phone
from app.services import incidents, notifications, support_contacts

log = logging.getLogger(__name__)

# Uygulaması olmayan müşteriye giden bildirimler (metin anahtarı; trip_updates.CUSTOMER_TEXTS).
OFFLINE_KEYS = (
    "driver_assigned", "daily_driver_assigned_all", "driver_card", "driver_en_route", "driver_en_route_noeta",
    "driver_arrived", "meeting_guide", "flight_delay_customer", "flight_delay_customer_unassigned", "no_show",
    "new_message", "driver_replaced", "driver_late", "flight_cancelled_customer", "flight_diverted_customer",
    "flight_no_missing", "booking_changed", "booking_cancelled", "booking_cancelled_norefund",
    "booking_cancelled_partner",
    "booking_cancelled_by_us", "booking_cancelled_by_us_plain", "return_coupon", "overage_charge", "change_charge", "extra_passengers_form",
)
# Uygulama metni "uygulamayı açın" diyen bildirimlerin WhatsApp/SMS metni (bağlantı web'e açılır).
OFFLINE_TEXT = {"new_message": "new_message_offline"}
# Sürücü art arda yazarsa iş başına bu süre içinde tek "sürücünüz yazdı" iletisi.
MESSAGE_ALERT_GAP = timedelta(minutes=15)
# Bu süreden eski iletiye SMS yedeği gönderilmez (bilgi bayatlamıştır).
FALLBACK_MAX_AGE = timedelta(hours=6)
# Arka plan gönderimi kaybolan (süreç yeniden başladı) kuyruktaki ileti bu süreden sonra dakikalık işle gider.
QUEUED_GRACE = timedelta(minutes=2)
BATCH = 50

STATUS_ORDER = {"sending": 0, "sent": 1, "delivered": 2, "read": 3}
FINAL_OK = ("delivered", "read")

# Şablon gövdesinin sabit satırları (Meta şablonu ile SMS aynı dilde).
LABELS: dict[str, tuple[str, str, str]] = {
    # dil: (Rezervasyon, Ayrıntılar, kapanış)
    "tr": ("Rezervasyon", "Ayrıntılar", "Bu ileti rezervasyonunuzla ilgili otomatik bir bilgilendirmedir."),
    "en": ("Booking", "Details", "This is an automated message about your booking."),
    "de": ("Buchung", "Details", "Dies ist eine automatische Nachricht zu Ihrer Buchung."),
    "ru": ("Бронирование", "Подробнее", "Это автоматическое сообщение о вашем бронировании."),
    "es": ("Reserva", "Detalles", "Este es un mensaje automático sobre su reserva."),
    "fr": ("Réservation", "Détails", "Ceci est un message automatique concernant votre réservation."),
    "it": ("Prenotazione", "Dettagli", "Questo è un messaggio automatico sulla sua prenotazione."),
    "pt": ("Reserva", "Detalhes", "Esta é uma mensagem automática sobre sua reserva."),
    "ar": ("الحجز", "التفاصيل", "هذه رسالة تلقائية بخصوص حجزك."),
    "zh": ("预订", "详情", "这是一条关于您预订的自动消息。"),
    "ja": ("ご予約", "詳細", "ご予約に関する自動送信メッセージです。"),
    "ko": ("예약", "자세히 보기", "예약 관련 자동 안내 메시지입니다."),
}

_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_KEY = "pending_customer_alerts"
_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="alerts")
_futures: set[Future] = set()


# --- Şablonlar --------------------------------------------------------------------------------


def text_key(key: str) -> str:
    return OFFLINE_TEXT.get(key, key)


def template_name(key: str) -> str:
    return f"gt_{text_key(key)}"


def _texts(key: str, locale: str) -> tuple[str, str]:
    from app.services.trip_updates import CUSTOMER_TEXTS

    texts = CUSTOMER_TEXTS[text_key(key)]
    return texts.get(locale) or texts["en"]


def _wa_safe(text: str) -> str:
    # driver_card: "{color}{vehicle}" yan yana değişken Meta'da reddedilir; renk araç değerine katılır.
    return text.replace("{color}{vehicle}", "{vehicle}")


def template_body(key: str, locale: str) -> str:
    """Meta'ya onaya gönderilecek şablon gövdesi (adlandırılmış değişkenler {{ad}})."""
    title, body = (_wa_safe(x) for x in _texts(key, locale))
    booking, details, closing = LABELS.get(locale, LABELS["en"])
    help_label = support_contacts.HELP_LABEL.get(locale, support_contacts.HELP_LABEL["en"])
    raw = (f"*{title}*\n\n{body}\n\n{booking}: {{booking_code}}\n{details}: {{link}}\n{help_label}: {{help}}\n\n"
           f"{closing}")
    return _PLACEHOLDER.sub(lambda m: "{{" + m.group(1) + "}}", raw)


def template_params(key: str, locale: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"\{\{([a-z_]+)\}\}", template_body(key, locale))))


def template_language(locale: str) -> str:
    approved = {x.strip() for x in get_settings().whatsapp_template_languages.split(",") if x.strip()}
    return locale if locale in approved else "en"


def _params(key: str, locale: str, values: dict[str, str]) -> dict[str, str]:
    values = dict(values)
    if key == "driver_card":
        values["vehicle"] = f"{values.get('color', '')}{values.get('vehicle', '')}".strip()
    # Meta boş değişkeni reddeder.
    return {name: (str(values.get(name) or "").strip() or "-")[:300] for name in template_params(key, locale)}


class _Safe(dict):
    def __missing__(self, key: str) -> str:
        return ""


def _sms_text(key: str, locale: str, values: dict[str, str], db: Session) -> str:
    title, body = (t.format_map(_Safe(values)) for t in _texts(key, locale))
    return f"{title}. {body}\n{values['link']}\n{support_contacts.help_line(db, locale)}"


# --- Kuyruğa alma (işlem içinde) ---------------------------------------------------------------


def _recent_message_alert(db: Session, leg: BookingLeg, now: datetime) -> bool:
    return db.scalar(select(OutboundMessage.id).where(
        OutboundMessage.booking_leg_id == leg.id, OutboundMessage.code == "new_message",
        OutboundMessage.created_at > now - MESSAGE_ALERT_GAP).limit(1)) is not None


def deliver(db: Session, leg: BookingLeg, code: str, key: str, values: dict[str, str],
            now: datetime | None = None, update_id: uuid.UUID | None = None) -> OutboundMessage | None:
    """Kritik bildirimi kuyruğa alır; commit sonrası WhatsApp ya da SMS ile gider. Push jetonu olan müşteride ileti
    push onayını bekler (`update_id`: push'un `trip_updates` kaydı)."""
    if key not in OFFLINE_KEYS:
        return None
    booking = leg.booking
    customer = booking.customer
    phone = customer.user.phone if customer.user is not None else None
    if not phone or (customer.push_token and update_id is None):
        return None
    now = now or datetime.now(timezone.utc)
    if code == "new_message" and _recent_message_alert(db, leg, now):
        return None
    locale = booking.locale
    values = {**values, "booking_code": booking.booking_code, "link": notifications.booking_url(booking),
              "help": support_contacts.contact_text(db)}
    msg = OutboundMessage(id=uuid.uuid4(), customer_id=customer.id, booking_leg_id=leg.id, code=code,
                          phone_index=blind_index(phone), status="push_wait" if customer.push_token else "queued",
                          trip_update_id=update_id if customer.push_token else None,
                          sms_text=_sms_text(key, locale, values, db), created_at=now, updated_at=now)
    if wa.enabled():
        language = template_language(locale)
        msg.channel, msg.template = "whatsapp", template_name(key)
        msg.payload = json.dumps({"language": wa.meta_language(language),
                                  "params": _params(key, language, values)}, ensure_ascii=False)
    else:
        msg.channel = "sms"
    db.add(msg)
    if msg.status == "queued":
        db.info.setdefault(_KEY, []).append(msg.id)
    return msg


def confirm_push(db: Session, customer_id: uuid.UUID, update_ids: list[uuid.UUID]) -> None:
    """Uygulama bildirimi gösterdi: bekleyen WhatsApp/SMS yedeği silinir."""
    db.execute(delete(OutboundMessage).where(
        OutboundMessage.customer_id == customer_id, OutboundMessage.status == "push_wait",
        OutboundMessage.trip_update_id.in_(update_ids)).execution_options(synchronize_session=False))


def push_failed(db: Session, update_id: uuid.UUID, now: datetime) -> None:
    """Push hiç gönderilemedi: onay beklenmeden yedek kanala geçilir (commit sonrası)."""
    msg = db.scalar(select(OutboundMessage).where(OutboundMessage.trip_update_id == update_id,
                                                  OutboundMessage.status == "push_wait")
                    .with_for_update(skip_locked=True))
    if msg is not None:
        msg.status, msg.created_at = "queued", now
        db.info.setdefault(_KEY, []).append(msg.id)


@event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    for message_id in session.info.pop(_KEY, []):
        fut = _executor.submit(_send_queued, message_id)
        _futures.add(fut)
        fut.add_done_callback(_futures.discard)


@event.listens_for(Session, "after_rollback")
def _after_rollback(session: Session) -> None:
    session.info.pop(_KEY, None)


def drain(timeout: float = 10) -> None:
    """Bekleyen gönderimlerin bitmesini bekler (testler ve kapanış için)."""
    wait(list(_futures), timeout=timeout)


# --- Gönderim (işlem dışında, ayrı oturum) ------------------------------------------------------


def _phone(db: Session, msg: OutboundMessage) -> str | None:
    customer = db.get(Customer, msg.customer_id)
    return customer.user.phone if customer is not None and customer.user is not None else None


def _send_queued(message_id: uuid.UUID) -> None:
    from app.db import SessionLocal  # döngüsel içe aktarmayı önler

    try:
        with SessionLocal() as db:
            msg = db.scalar(select(OutboundMessage).where(OutboundMessage.id == message_id,
                                                          OutboundMessage.status == "queued")
                            .with_for_update(skip_locked=True))
            if msg is not None:
                _process(db, msg, datetime.now(timezone.utc))
                db.commit()
    except Exception:  # noqa: BLE001 - bildirim hatası hiçbir işlemi bozmamalı
        log.exception("müşteri bildirimi gönderilemedi")


def _process(db: Session, msg: OutboundMessage, now: datetime) -> None:
    """Kuyruktaki iletiyi gönderir. WhatsApp reddedilirse hemen SMS'e düşer."""
    phone = _phone(db, msg)
    msg.updated_at = now
    if not phone:
        msg.status, msg.error = "failed", "telefon yok"
        return
    if msg.channel == "whatsapp":
        payload = json.loads(msg.payload or "{}")
        try:
            msg.provider_message_id = wa.get_whatsapp_sender().send_template(
                phone, msg.template or "", payload.get("language", "en"), payload.get("params", {}))[:120]
            msg.status = "sending"
            return
        except (wa.WhatsAppError, RuntimeError) as exc:  # RuntimeError: sağlayıcı bu arada kapatıldı
            msg.status, msg.error = "failed", str(exc)[:255]
            log.warning("WhatsApp gönderilemedi, SMS'e geçiliyor (%s)", msg.code)
        _sms_fallback(msg, phone, now)
        return
    msg.status = "sent" if _send_sms(msg, phone, msg.sms_text or "") else "failed"


def _send_sms(msg: OutboundMessage, phone: str, text: str) -> bool:
    try:
        get_sms_sender().send(phone, text)
    except Exception as exc:  # noqa: BLE001 - bildirim hatası işlemi bozmamalı
        incidents.report_exception(exc, kind="provider", code="sms_notification_failed",
                                   title="SMS bildirimi gönderilemedi", context={"template": msg.code})
        msg.error = str(exc)[:255]
        return False
    return True


def _sms_fallback(msg: OutboundMessage, phone: str, now: datetime) -> None:
    if msg.sms_fallback_at is not None or not msg.sms_text:
        return
    msg.sms_fallback_at = now
    _send_sms(msg, phone, msg.sms_text)


def run_fallbacks(db: Session, now: datetime) -> int:
    """Dakikalık iş: kaybolan kuyruk gönderimleri ile süresinde teslim edilmeyen ya da teslim edilemeyen WhatsApp
    iletilerinin SMS yedeği. Satırlar `skip_locked` ile alınır (arka plan gönderimi ve teslim bildirimiyle yarışmaz)."""
    count = 0
    ack_wait = timedelta(minutes=get_settings().push_ack_minutes)
    for msg in db.scalars(select(OutboundMessage).where(
            OutboundMessage.status == "push_wait", OutboundMessage.created_at <= now - ack_wait)
            .order_by(OutboundMessage.created_at).limit(BATCH).with_for_update(skip_locked=True)).all():
        if msg.created_at <= now - FALLBACK_MAX_AGE:
            db.delete(msg)  # bilgi bayatladı
            continue
        msg.created_at = now  # SMS yedeğinin süresi WhatsApp'ın gönderildiği andan sayılır
        _process(db, msg, now)
        count += 1
    db.flush()
    for msg in db.scalars(select(OutboundMessage).where(
            OutboundMessage.status == "queued", OutboundMessage.created_at <= now - QUEUED_GRACE,
            OutboundMessage.created_at > now - FALLBACK_MAX_AGE)
            .order_by(OutboundMessage.created_at).limit(BATCH).with_for_update(skip_locked=True)).all():
        _process(db, msg, now)
        count += 1
    wait_for = timedelta(minutes=get_settings().whatsapp_sms_fallback_minutes)
    for msg in db.scalars(select(OutboundMessage).where(
            OutboundMessage.channel == "whatsapp",
            OutboundMessage.sms_fallback_at.is_(None),
            OutboundMessage.status.in_(("sending", "sent", "failed")),
            OutboundMessage.created_at > now - FALLBACK_MAX_AGE,
            (OutboundMessage.status == "failed") | (OutboundMessage.created_at <= now - wait_for),
    ).order_by(OutboundMessage.created_at).limit(BATCH).with_for_update(skip_locked=True)).all():
        phone = _phone(db, msg)
        if phone:
            _sms_fallback(msg, phone, now)
            count += 1
        else:
            msg.sms_fallback_at = now
    return count


# --- Netgsm teslim bildirimi ------------------------------------------------------------------


def webhook_secret_ok(given: str) -> bool:
    expected = get_settings().whatsapp_webhook_secret
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def _status_items(payload: object) -> list[dict]:
    """Netgsm bildirimi tek nesne, liste ya da {statuses|data: [...]} olarak gelebilir; durum içerenler alınır."""
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict):
        nested = payload.get("statuses") or payload.get("data")
        items = nested if isinstance(nested, list) else [nested] if isinstance(nested, dict) else [payload]
    else:
        return []
    return [x for x in items if isinstance(x, dict) and x.get("status") in (*STATUS_ORDER, "failed")]


def _match(db: Session, item: dict, now: datetime) -> OutboundMessage | None:
    message_id = str(item.get("id") or "")[:120]
    if message_id:
        msg = db.scalar(select(OutboundMessage).where(OutboundMessage.provider_message_id == message_id)
                        .order_by(OutboundMessage.created_at.desc()).limit(1).with_for_update())
        if msg is not None:
            return msg
    # Netgsm gönderim yanıtındaki kimlik ile bildirimdeki (wamid) kimlik farklı olabilir. Yalnızca "delivered" ve
    # "failed" alıcı numarasıyla eşlenir: durumlar sırayla geldiğinden son 24 saatteki sonucu belli olmayan EN ESKİ
    # WhatsApp iletisine yazılır. "sent" ve "read" eşlenmez (yeni bir iletiyi yanlışlıkla teslim edilmiş saydırmasın).
    if item["status"] not in ("delivered", "failed"):
        return None
    recipient = str(item.get("recipient_id") or item.get("to") or "")
    try:
        phone = normalize_phone("+" + recipient.lstrip("+"))
    except ValueError:
        return None
    return db.scalar(select(OutboundMessage).where(
        OutboundMessage.channel == "whatsapp", OutboundMessage.phone_index == blind_index(phone),
        OutboundMessage.status.in_(("sending", "sent")),
        OutboundMessage.created_at > now - timedelta(hours=24),
    ).order_by(OutboundMessage.created_at).limit(1).with_for_update())


def _error_text(item: dict) -> str | None:
    errors = item.get("errors")
    first = errors[0] if isinstance(errors, list) and errors and isinstance(errors[0], dict) else {}
    return f"{first.get('code', '')} {first.get('title', '')}".strip()[:255] or None


def apply_status(db: Session, payload: object, now: datetime) -> int:
    """Teslim bildirimlerini işler; "failed" gelen iletinin SMS yedeği hemen gönderilir. İşlenen sayıyı döner."""
    count = unmatched = 0
    for item in _status_items(payload):
        msg = _match(db, item, now)
        if msg is None:
            unmatched += 1
            continue
        status = item["status"]
        if status == "failed":
            if msg.status in FINAL_OK:
                continue
            msg.status, msg.error = "failed", _error_text(item)
            phone = _phone(db, msg)
            if phone:
                _sms_fallback(msg, phone, now)
        elif msg.status != "failed" and STATUS_ORDER[status] > STATUS_ORDER.get(msg.status, -1):
            msg.status = status
        msg.updated_at = now
        count += 1
    if unmatched:
        # Numara ve kimlik yazılmaz; canlıda kimlik eşleşmesinin doğrulanması için yalnızca sayı.
        log.warning("WhatsApp teslim bildirimi: %d durum hiçbir iletiyle eşleşmedi", unmatched)
    return count
