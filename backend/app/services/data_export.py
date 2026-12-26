"""KVKK m.11 / GDPR m.15 erişim talebi: müşterinin kendi verilerinin dökümü (SEC-DATA-5, K-87).

Admin tek tuşla indirir; dosya müşteriye güvenli kanaldan iletilir. Döküm yalnızca o müşteriye ait verileri içerir:
sürücü kimliği (başkasının kişisel verisi), personel bilgisi, iç kimlikler, jeton ve parola özetleri girmez.
Yeni bir kişisel veri alanı eklendiğinde buraya da eklenmelidir (anonimleştirme kapsamı: app.services.privacy).
Bilinçli dışarıda kalanlar: OTP kayıtları (dakikalar içinde geçersiz, kısa süre tutulur), uygulama içi bildirim akışı
(trip_updates: sürücü adı ve plaka taşır), personelin talep notu ve sağlayıcı hata ekleri (iç bilgi).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.currency import currency_for_phone
from app.models import (
    AuthSession,
    Booking,
    BookingActivity,
    CallSession,
    BookingLeg,
    BookingPassenger,
    Consent,
    Coupon,
    Customer,
    DataRequest,
    Invoice,
    Notification,
    Payment,
    OutboundMessage,
    Refund,
    TripEvent,
    TripMessage,
    TripRating,
)
from app.services import partners
from app.services.passengers import mask_id_number

FORMAT_VERSION = 1

# İşleme amaçları ve aktarılan taraflar. Tek kaynak burasıdır; docs/yasal_ve_guvenlik.md "Aktarılan taraflar" ile
# aynı tutulur (aydınlatma metni hukukçu onayında). Yeni bir dış servis eklenince ikisi birlikte güncellenir.
PURPOSES = [
    "Transfer rezervasyonunun alınması, planlanması ve yürütülmesi",
    "Ödeme, iade ve faturalandırma",
    "Yolculuk sırasında sürücüyle iletişim ve bildirimler",
    "Yolcu bilgilerinin yasal bildirimi (U-ETDS)",
    "Yasal yükümlülükler (vergi, tüketici mevzuatı) ve hukuki taleplere karşı kayıt",
]
RECIPIENTS = [
    ("Yolculuğu yapan sürücü: yolcu adı, yolcu ve bagaj sayısı, alış ve bırakış adresi, uçuş bilgisi, müşteri notu, "
    "uygulama içi mesajlar (telefon numarası paylaşılmaz)"),
    "PayTR (ödeme kuruluşu): ad, telefon, e-posta, IP adresi, ödeme tutarı (kart bilgisi yalnızca PayTR sayfasında girilir)",
    "Netgsm (SMS) ve Firebase (bildirim): telefon numarası ya da cihaz jetonu ve bildirim metni",
    ("Netgsm WhatsApp Business ve Meta (WhatsApp, yurt dışı): uygulamasız müşteriye yolculuk bildiriminde telefon "
     "numarası, sürücü adı, araç ve plaka, rezervasyon kodu ve bağlantısı"),
    ("Netgsm Netsantral (maskeli arama): arama başlatıldığında müşteri ve sürücünün telefon numarası (iki taraf da "
     "birbirinin numarasını görmez)"),
    "Google (adres arama ve harita): yazılan adres metni ve rota koordinatları",
    "AeroDataBox (uçuş durumu): uçuş numarası ve tarih",
    "Cloudflare (saldırı koruması, yurt dışı): IP adresi ve bağlantı bilgisi; site ve uygulama trafiği üzerinden geçer",
    ("Ulaştırma ve Altyapı Bakanlığı (U-ETDS, yasal bildirim): yolcu adı, soyadı, uyruğu, cinsiyeti, kimlik ya da "
     "pasaport numarası ve sefer bilgisi"),
    ("Rezervasyonu yapan otel ya da villa (yalnızca otelin yaptığı rezervasyonda): rezervasyonun durumu, sürücünün "
     "adı ve aracı"),
]


def _v(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _row(obj, fields: list[str]) -> dict:
    return {f: _v(getattr(obj, f)) for f in fields}


def _own_reason(reason: str | None) -> str | None:
    # execute_refund'ın eklediği sağlayıcı sonucu son eki (" | belirsiz: ...", " | hata: ...") iç bilgidir.
    return reason.split(" | ", 1)[0] if reason else reason


def build_customer_export(db: Session, c: Customer, now: datetime) -> dict:
    u = c.user
    # Otelin ödemediği kayıt misafire açılmamıştır (listede de görünmez).
    bookings = list(db.scalars(select(Booking).where(Booking.customer_id == c.id, partners.guest_visible())
                               .order_by(Booking.created_at)))
    booking_ids = [b.id for b in bookings]
    legs_by_booking: dict = {}
    leg_ids = []
    for leg in db.scalars(select(BookingLeg).where(BookingLeg.booking_id.in_(booking_ids)).order_by(BookingLeg.leg_order)):
        legs_by_booking.setdefault(leg.booking_id, []).append(leg)
        leg_ids.append(leg.id)
    # K-96: otelin kartıyla yapılan ödeme misafirin verisi değildir; misafirin verdiği bahşiş kalır.
    hotel_ids = {b.id for b in bookings if b.partner_id is not None}
    payments = [p for p in db.scalars(select(Payment).where(Payment.booking_id.in_(booking_ids))
                                      .order_by(Payment.created_at))
                if p.booking_id not in hotel_ids or p.purpose == "tip"]
    passengers_by_booking: dict = {}
    for p in db.scalars(select(BookingPassenger).where(BookingPassenger.booking_id.in_(booking_ids))
                        .order_by(BookingPassenger.position)):
        passengers_by_booking.setdefault(p.booking_id, []).append(p)
    refunds = list(db.scalars(select(Refund).where(Refund.payment_id.in_([p.id for p in payments]))
                              .order_by(Refund.created_at)))
    messages = list(db.scalars(select(TripMessage).where(TripMessage.booking_leg_id.in_(leg_ids))
                               .order_by(TripMessage.created_at)))
    ratings = list(db.scalars(select(TripRating).where(TripRating.booking_leg_id.in_(leg_ids))))
    invoices = list(db.scalars(select(Invoice).where(Invoice.booking_id.in_(booking_ids))))
    trip_events = list(db.scalars(select(TripEvent).where(TripEvent.booking_leg_id.in_(leg_ids))
                                  .order_by(TripEvent.occurred_at)))
    # Yolculuk geçmişinde yalnızca müşterinin kendi adımları (sürücü ve personel adımları onların verisidir).
    activities = list(db.scalars(select(BookingActivity).where(
        BookingActivity.booking_id.in_(booking_ids), BookingActivity.actor_type == "customer")
        .order_by(BookingActivity.occurred_at)))
    code_of = {b.id: b.booking_code for b in bookings}
    leg_code = {leg.id: code_of[leg.booking_id] for legs in legs_by_booking.values() for leg in legs}
    pay_code = {p.id: code_of[p.booking_id] for p in payments}

    def leg_out(leg: BookingLeg) -> dict:
        out = _row(leg, ["leg_order", "status", "pickup_at", "pickup_address", "dropoff_address", "pickup_lat",
                         "pickup_lng", "dropoff_lat", "dropoff_lng", "distance_km", "duration_minutes",
                         "passenger_status", "passenger_status_at", "arrived_at", "no_show_at"])
        out["pickup_region"] = leg.pickup_region.name if leg.pickup_region else None
        out["dropoff_region"] = leg.dropoff_region.name if leg.dropoff_region else None
        out["flight"] = _row(leg.flight, ["flight_no", "direction", "scheduled_at", "estimated_at", "status"]) \
            if leg.flight else None
        return out

    def booking_out(b: Booking) -> dict:
        out = _row(b, ["booking_code", "status", "booking_type", "service_type", "passenger_name", "passenger_count",
                       "luggage_count", "child_seat_count", "is_round_trip", "note", "locale", "total_amount",
                       "currency", "created_at", "cancelled_at", "cancel_reason", "cash_by_driver",
                       "payment_plan", "card_amount", "cash_amount", "discount_amount"])
        out["vehicle_type"] = b.vehicle_type.name if b.vehicle_type else None
        if b.partner_id is not None:  # K-96: tutarlar otelle platform arasındadır, misafirin verisi değildir
            for key in ("total_amount", "currency", "payment_plan", "card_amount", "cash_amount", "discount_amount"):
                out.pop(key, None)
            out["booked_by"] = b.partner.name
        out["legs"] = [leg_out(leg) for leg in legs_by_booking.get(b.id, [])]
        # K-94: yolcu adları, uyruk ve cinsiyet; kimlik no maskeli (son 3 hane).
        out["passengers"] = [{"first_name": p.first_name, "last_name": p.last_name, "nationality": p.nationality,
                              "gender": p.gender, "id_number": mask_id_number(p.id_number)}
                             for p in passengers_by_booking.get(b.id, [])]
        return out

    return {
        "format_version": FORMAT_VERSION,
        "generated_at": now.isoformat(),
        "controller": "Getaway Transfers (getawaytransfers.com)",
        "purposes": PURPOSES,
        "recipients": RECIPIENTS,
        "account": {
            "full_name": c.full_name,
            "phone": u.phone,
            "email": c.email,
            "country_code": c.country_code,
            "locale": c.locale,
            "currency": _v(currency_for_phone(u.phone)),  # K-105
            "created_at": _v(c.created_at),
            "verified_at": _v(c.verified_at),
            "deleted_at": _v(c.deleted_at),
            "last_login_at": _v(u.last_login_at),
            "push_notifications_device_registered": c.push_token is not None,
        },
        "consents": [_row(x, ["consent_type", "version", "accepted", "accepted_at", "ip"]) for x in db.scalars(
            select(Consent).where(Consent.customer_id == c.id).order_by(Consent.accepted_at))],
        "bookings": [booking_out(b) for b in bookings],
        "extra_charges": [{"booking_code": b.booking_code, **_row(c, ["kind", "status", "amount", "currency",
                                                                      "extra_hours", "extra_km", "paid_at"])}
                          for b in bookings for c in b.charges],
        "coupons": [_row(x, ["code", "kind", "percent", "valid_until", "used_at"]) for x in db.scalars(
            select(Coupon).where(Coupon.customer_id == c.id).order_by(Coupon.created_at))],
        "payments": [{"booking_code": pay_code[p.id], **_row(p, ["purpose", "provider", "manual_method", "amount",
                                                                 "currency", "status", "paid_at", "created_at"])}
                     for p in payments],
        "refunds": [{"booking_code": pay_code[r.payment_id], "reason": _own_reason(r.reason),
                     **_row(r, ["amount", "refund_percent", "status", "created_at"])} for r in refunds],
        "invoices": [{"booking_code": code_of[i.booking_id], **_row(i, ["type", "status", "issued_at"])}
                     for i in invoices],
        "trip_messages": [{"booking_code": leg_code[m.booking_leg_id],
                           **_row(m, ["sender", "body", "translated_body", "translated_lang", "created_at"])}
                          for m in messages],
        # K-92: WhatsApp/SMS bildirim kaydı (metin hariç) ve müşterinin başlattığı maskeli aramalar.
        "notifications_sent": [{"booking_code": leg_code.get(n.booking_leg_id),
                                **_row(n, ["code", "channel", "status", "sms_fallback_at", "created_at"])}
                               for n in db.scalars(select(OutboundMessage).where(OutboundMessage.customer_id == c.id)
                                                   .order_by(OutboundMessage.created_at))],
        "calls": [{"booking_code": leg_code[x.booking_leg_id], **_row(x, ["status", "created_at"])}
                  for x in db.scalars(select(CallSession).where(CallSession.booking_leg_id.in_(leg_ids),
                                                                CallSession.initiator == "customer")
                                      .order_by(CallSession.created_at))],
        "ratings": [{"booking_code": leg_code[r.booking_leg_id],
                     **_row(r, ["stars", "comment", "tip_amount", "currency", "tip_status", "created_at"])}
                    for r in ratings],
        "trip_events": [{"booking_code": leg_code[e.booking_leg_id],
                         **_row(e, ["event_type", "occurred_at", "latitude", "longitude"])} for e in trip_events],
        "app_activity": [{"booking_code": code_of[a.booking_id],
                          **_row(a, ["event", "occurred_at", "platform", "app_version", "location"])}
                         for a in activities],
        # Not alanı personelin iç notu olabileceğinden dökümde yer almaz.
        "data_requests": [_row(r, ["request_type", "status", "created_at", "due_at", "completed_at"])
                          for r in db.scalars(select(DataRequest).where(DataRequest.customer_id == c.id)
                                              .order_by(DataRequest.created_at))],
        "sessions": [_row(s, ["created_at", "expires_at", "revoked_at", "device_info", "ip"]) for s in db.scalars(
            select(AuthSession).where(AuthSession.user_id == c.user_id).order_by(AuthSession.created_at))],
        "notifications": [_row(n, ["channel", "template_code", "status", "sent_at", "created_at"]) for n in db.scalars(
            select(Notification).where(Notification.recipient_type == "customer", Notification.recipient_id == c.id)
            .order_by(Notification.created_at))],
    }
