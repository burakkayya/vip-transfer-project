"""Zamanlanmış görevler. Her fonksiyon tek işlemde çalışır ve etkilenen kayıt sayısını döner.

ARQ worker'ı (app/worker.py) bunları periyodik çağırır.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import and_, delete, exists, or_, select, update
from sqlalchemy.orm import Session

from app.errors import ServiceUnavailable
from app.localtime import local_date
from app.models import (
    Booking,
    BookingLeg,
    BookingPassenger,
    EmptyLegOptin,
    Document,
    Driver,
    DriverVehicleAssignment,
    ExchangeRate,
    FlightInfo,
    OtpChallenge,
    Payment,
    Refund,
    TripIssue,
    TripMessage,
    TripUpdate,
    Vehicle,
)
from app.providers import fx
from app.services.quotes import latest_exchange_rate
from app.models.enums import (
    BookingStatus,
    DocumentOwner,
    DocumentStatus,
    DocumentType,
    DriverStatus,
    LegStatus,
    PaymentProviderCode,
    RefundStatus,
    VehicleStatus,
)
from app.services import audit, dispatch, driver_tools, flight_tracking, incidents, meeting, payments, system_settings
from app.services import coupons, empty_legs, passengers

log = logging.getLogger(__name__)


def purge_flight_data(db: Session, now: datetime) -> int:
    """K-18/K-31: `purge_at` dolan uçuş bilgisi silinir. `purge_at`: yolculuk tamamlanınca ve rezervasyon
    iptal edilince o an (PRIV-10); hiç tamamlanmazsa alıştan 48 saat sonra (bookings.FLIGHT_PURGE_FALLBACK).
    Saatlik iş olduğu için gerçek silme en geç bir saat içinde olur."""
    result = db.execute(delete(FlightInfo).where(FlightInfo.purge_at <= now))
    return result.rowcount or 0


def purge_passenger_identities(db: Session, now: datetime) -> int:
    """K-94: U-ETDS yolcu kimlikleri `purge_at` dolunca silinir (son bacağın alışından, iptalde iptalden 24 saat
    sonra; passengers.purge_at_for). Saatlik iş; gerçek silme en geç bir saat içinde olur.

    Bakanlığın hata iletisi yolcu adı içerebilir (maskeleme yalnızca kimlik numarasını kapsar): aynı
    rezervasyonun U-ETDS kayıtlarındaki `last_error` da boşaltılır (durum kodları kalır)."""
    from app.services import uetds

    booking_ids = list(db.scalars(select(BookingPassenger.booking_id).where(BookingPassenger.purge_at <= now)
                                  .distinct()))
    result = db.execute(delete(BookingPassenger).where(BookingPassenger.purge_at <= now))
    if booking_ids:
        uetds.clear_error_messages(db, booking_ids)
    return result.rowcount or 0


def purge_trip_messages(db: Session, now: datetime) -> int:
    """K-50: yolculuk sohbeti ve uygulama içi bildirimler alış zamanından 30 gün sonra silinir."""
    cutoff = now - timedelta(days=30)
    old_legs = select(BookingLeg.id).where(BookingLeg.pickup_at < cutoff)
    removed = db.execute(delete(TripMessage).where(TripMessage.booking_leg_id.in_(old_legs))).rowcount or 0
    removed += db.execute(delete(TripUpdate).where(TripUpdate.created_at < cutoff)).rowcount or 0
    # K-101: şoförün sorun bildirimindeki serbest not ve konum; bildirimin türü ve sonucu kalır.
    removed += db.execute(update(TripIssue).where(
        TripIssue.booking_leg_id.in_(old_legs),
        or_(TripIssue.note.is_not(None), TripIssue.resolution_note.is_not(None), TripIssue.latitude.is_not(None)))
        .values(note=None, resolution_note=None, latitude=None, longitude=None)).rowcount or 0
    # K-101: yolda araç değiştirilen yer; değişimin zamanı kalır.
    removed += db.execute(update(BookingLeg).where(BookingLeg.pickup_at < cutoff, BookingLeg.relay_lat.is_not(None))
                          .values(relay_lat=None, relay_lng=None)).rowcount or 0
    # K-99: şoförün boş dönüş onayı ve yaşadığı ilçe.
    removed += db.execute(delete(EmptyLegOptin).where(EmptyLegOptin.booking_leg_id.in_(old_legs))).rowcount or 0
    return removed


def refresh_exchange_rate(db: Session, now: datetime) -> int:
    """K-33, K-88: EUR/TRY kurları TCMB'den otomatik alınır (efektif satış ve döviz alış). İkisi de
    değişmediyse yeni kayıt açılmaz.

    Kaynağa ulaşılamazsa son kur geçerli kalır (rezervasyonlar kuru zaten dondurur).
    """
    try:
        rates = fx.fetch_rates()
    except ServiceUnavailable as exc:
        log.warning("kur güncellenemedi: %s", exc)
        return 0
    last = latest_exchange_rate(db, now)
    # Alış kuru yayımlanmadıysa satış kuru yine güncellenir; hakediş son bilinen alış kuruyla sürer.
    buying = rates.buying if rates.buying is not None else (last.buying_rate if last is not None else None)
    if rates.buying is None:
        log.warning("TCMB alış kuru yok; son bilinen alış kuru kullanılıyor")
    if last is not None and last.rate == rates.selling and last.buying_rate == buying:
        return 0
    db.add(ExchangeRate(rate=rates.selling, buying_rate=buying, source="tcmb", valid_from=now))
    return 1


def expire_documents(db: Session, now: datetime) -> int:
    """Süresi dolan belgeyi işaretler; zorunlu belgesi düşen sürücü/araç pasife alınır."""
    today = local_date(now)
    docs = list(
        db.scalars(
            select(Document).where(
                Document.status == DocumentStatus.APPROVED, Document.valid_until < today
            )
        )
    )
    for doc in docs:
        doc.status = DocumentStatus.EXPIRED
        audit.record(db, actor_id=None, action="document.expired", entity_type="document", entity_id=doc.id)
    db.flush()

    for owner_type in (DocumentOwner.DRIVER, DocumentOwner.VEHICLE):
        owner_ids = {d.owner_id for d in docs if d.owner_type is owner_type}
        for owner_id in owner_ids:
            if not dispatch.missing_documents(db, owner_type, owner_id, today):
                continue
            if owner_type is DocumentOwner.DRIVER:
                driver = db.get(Driver, owner_id)
                if driver and driver.status is DriverStatus.APPROVED:
                    driver.status = DriverStatus.PASSIVE
                    driver.is_online = False
                    audit.record(db, actor_id=None, action="driver.auto_passive",
                                 entity_type="driver", entity_id=driver.id)
                    # REV-A-5: elle askıya almadaki gibi yolcu alınmamış işler havuza döner, teklifler geri
                    # çekilir, oturumlar kapanır. Başlamış (yolcu araçta) yolculuk sürücüde kalır; sürücü onu
                    # yeniden giriş yapıp bitirebilir (deps.current_driver).
                    dispatch.release_driver(db, driver, actor_id=None, ip=None, now=now)
            else:
                vehicle = db.get(Vehicle, owner_id)
                if vehicle and vehicle.status is VehicleStatus.ACTIVE:
                    vehicle.status = VehicleStatus.PASSIVE
                    audit.record(db, actor_id=None, action="vehicle.auto_passive",
                                 entity_type="vehicle", entity_id=vehicle.id)
                    _release_vehicle_jobs(db, vehicle, now)
    return len(docs)


def _release_vehicle_jobs(db: Session, vehicle: Vehicle, now: datetime) -> None:
    """K-101: pasife düşen aracın yola çıkılmamış işleri havuza döner; şoföre ve personele haber gider.
    Yoldaki işe dokunulmaz, alarmda belirtilir."""
    legs = list(db.scalars(select(BookingLeg).where(
        BookingLeg.vehicle_id == vehicle.id, BookingLeg.status.in_(dispatch.ACTIVE_LEG_STATUSES))
        .with_for_update(of=BookingLeg)))
    waiting = [leg for leg in legs if leg.status is LegStatus.ASSIGNED and leg.relay_at is None]
    for leg in waiting:
        dispatch.release_leg(db, leg, actor_id=None, now=now, ip=None, reason="vehicle_document_expired")
    if legs:
        context = {"vehicle_id": vehicle.id, "released_leg_ids": [str(leg.id) for leg in waiting],
                   "active_leg_ids": [str(leg.id) for leg in legs if leg not in waiting]}
        db.commit()
        incidents.alarm("vehicle_expired_jobs_released", "Araç belgesi doldu, işleri havuza döndü",
                        kind="operations", location=str(vehicle.id), context=context)


DOCUMENT_NAMES = {
    DocumentType.PERSONAL_ID: "Kimlik", DocumentType.DRIVER_LICENSE: "Sürücü belgesi",
    DocumentType.SRC: "SRC belgesi", DocumentType.TURSAB: "TÜRSAB belgesi",
    DocumentType.TOURISM_PERMIT: "Turizm taşımacılığı yetki belgesi", DocumentType.CRIMINAL_RECORD: "Adli sicil kaydı",
    DocumentType.VEHICLE_REGISTRATION: "Araç ruhsatı", DocumentType.VEHICLE_INSURANCE: "Araç sigortası",
    DocumentType.VEHICLE_INSPECTION: "Araç muayenesi", DocumentType.COMMERCIAL_PLATE: "Ticari plaka yetkisi",
    DocumentType.D2_PERMIT: "D2 yetki belgesi",
}
EXPIRY_WARNINGS = (7, 30)  # gün; yakın eşik önce


def warn_expiring_documents(db: Session, now: datetime) -> int:
    """K-101: süresi yaklaşan onaylı belge için şoföre 30 ve 7 gün önce birer uyarı."""
    from app.services.trip_updates import to_driver_account

    today = local_date(now)
    count = 0
    for doc in db.scalars(select(Document).where(
            Document.status == DocumentStatus.APPROVED, Document.valid_until >= today,
            Document.valid_until <= today + timedelta(days=max(EXPIRY_WARNINGS)))
            .with_for_update(skip_locked=True)):
        left = (doc.valid_until - today).days
        threshold = next(t for t in EXPIRY_WARNINGS if left <= t)
        if doc.expiry_warned_days is not None and doc.expiry_warned_days <= threshold:
            continue
        doc.expiry_warned_days = threshold
        if _renewal_uploaded(db, doc):
            continue
        for driver in _document_drivers(db, doc):
            to_driver_account(db, driver, "document_expiring", document=DOCUMENT_NAMES.get(doc.doc_type, "Belge"),
                              days=left, date=doc.valid_until.strftime("%d.%m.%Y"))
            count += 1
    return count


def _renewal_uploaded(db: Session, doc: Document) -> bool:
    """Aynı sahip ve türde daha geç biten onaylı belge ya da incelemede bekleyen yenisi var mı."""
    return db.scalar(select(Document.id).where(
        Document.owner_type == doc.owner_type, Document.owner_id == doc.owner_id, Document.doc_type == doc.doc_type,
        Document.id != doc.id,
        or_(Document.status == DocumentStatus.PENDING,
            and_(Document.status == DocumentStatus.APPROVED,
                 or_(Document.valid_until.is_(None), Document.valid_until > doc.valid_until)))).limit(1)) is not None


def _document_drivers(db: Session, doc: Document) -> list[Driver]:
    if doc.owner_type is DocumentOwner.DRIVER:
        driver = db.get(Driver, doc.owner_id)
        return [driver] if driver is not None and driver.status is DriverStatus.APPROVED else []
    return list(db.scalars(select(Driver).join(
        DriverVehicleAssignment, DriverVehicleAssignment.driver_id == Driver.id).where(
        DriverVehicleAssignment.vehicle_id == doc.owner_id, DriverVehicleAssignment.valid_to.is_(None),
        Driver.status == DriverStatus.APPROVED)))


def cancel_unpaid_bookings(db: Session, now: datetime) -> int:
    minutes = int(system_settings.get(db, "pending_payment_minutes"))
    bookings = list(
        db.scalars(
            select(Booking).where(
                Booking.status == BookingStatus.PENDING_PAYMENT,
                # Admin girişinde ödeme süresi rezervasyonda yazılıdır (K-54); diğerlerinde genel süre.
                or_(
                    and_(Booking.payment_due_at.is_(None), Booking.created_at < now - timedelta(minutes=minutes)),
                    Booking.payment_due_at < now,
                ),
                # REV-C-1: reddedilmiş başarılı bildirimi olan (kartı çekilmiş olabilecek) rezervasyon
                # operasyon mutabakatı bitmeden otomatik iptal edilmez.
                ~exists().where(Payment.booking_id == Booking.id, payments.rejected_charge_filter()),
            )
            # Aynı anda gelen elle tahsilat veya kart bildirimi rezervasyonu kilitliyorsa bu tur atlanır;
            # kilit bırakıldığında rezervasyon artık ödeme beklemiyorsa iptal edilmez.
            .with_for_update(of=Booking, skip_locked=True)
        ).unique()
    )
    for b in bookings:
        b.status = BookingStatus.CANCELLED
        b.cancelled_at = now
        b.cancel_reason = "ödeme süresi doldu"
        for leg in b.legs:
            leg.status = LegStatus.CANCELLED
            if leg.flight is not None:
                leg.flight.purge_at = now  # PRIV-10: iptal edilen yolculuğun uçuş verisi beklemeden silinir
        passengers.reschedule_purge(db, b, now)  # K-94: yolcu kimlikleri iptalden 24 saat sonra silinir
        coupons.release(db, b)  # K-98: ödenmeyen rezervasyonun kuponu geri verilir
    return len(bookings)


def match_empty_legs(db: Session, now: datetime) -> int:
    """K-99: onay vermiş şoförlerin dönüşüne uyan, havuzda bekleyen işler."""
    return empty_legs.match_all(db, now)


def issue_return_coupons(db: Session, now: datetime) -> int:
    """K-98: onayından `return_coupon_delay_hours` saat geçen tek yön transferlere dönüş kuponu."""
    return coupons.issue_return(db, now)


# REV-A-7: sağlayıcı çağrısı 20 sn zaman aşımlıdır; bu süreden uzun PENDING kalan kart iadesinde süreç
# PENDING commit'i ile sonucun yazılması arasında kesilmiştir (çökme, yeniden başlatma).
STUCK_REFUND_MINUTES = 15


def mark_stuck_refunds_unknown(db: Session, now: datetime) -> int:
    """PENDING'de takılan kart iadelerini belirsiz (UNKNOWN) yapar: sağlayıcıda gerçekleşmiş olabilir,
    mutabakat gerekir. Elle tahsilatın iadesi (MANUAL) muhasebeyi beklediği için PENDING kalır.

    Not: iade kaydında güncellenme zamanı yok; eşik oluşturma zamanına göredir. Yeniden denenen eski bir
    iade sağlayıcı çağrısı sürerken UNKNOWN'a çekilse bile execute_refund sonucu üzerine yazar."""
    cutoff = now - timedelta(minutes=STUCK_REFUND_MINUTES)
    refunds = list(db.scalars(
        select(Refund)
        .join(Payment, Payment.id == Refund.payment_id)
        .where(Refund.status == RefundStatus.PENDING, Refund.created_at < cutoff,
               Payment.provider != PaymentProviderCode.MANUAL)
        .with_for_update(of=Refund, skip_locked=True)
    ))
    for refund in refunds:
        refund.status = RefundStatus.UNKNOWN
        audit.record(db, actor_id=None, action="refund.stuck_pending_unknown", entity_type="refund",
                     entity_id=refund.id, changes={"created_at": refund.created_at,
                                                   "threshold_minutes": STUCK_REFUND_MINUTES})
        log.error("iade PENDING'de takıldı, belirsiz yapıldı; mutabakat gerekli: refund=%s", refund.id)
        incidents.alarm("refund_stuck_pending", "İade beklemede takıldı, belirsiz işaretlendi; mutabakat gerekli",
                        kind="refund", level="critical", context={"refund_id": refund.id})
    return len(refunds)


def purge_otp_challenges(db: Session, now: datetime) -> int:
    result = db.execute(delete(OtpChallenge).where(OtpChallenge.created_at < now - timedelta(days=1)))
    return result.rowcount or 0


def expire_dispatch_offers(db: Session, now: datetime) -> int:
    return dispatch.expire_offers(db, now)


def refresh_flights(db: Session, now: datetime) -> int:
    """K-60: vadesi gelen geliş uçuşlarının tahmini iniş saati (takip kapalıysa hiçbir şey yapmaz)."""
    return flight_tracking.refresh_flights(db, now)


def send_driver_cards(db: Session, now: datetime) -> int:
    """K-62: alıştan bir gün önce müşteriye sürücü kartı (fotoğraf, diller, araç, renk, plaka)."""
    return meeting.send_driver_cards(db, now)


def whatsapp_sms_fallback(db: Session, now: datetime) -> int:
    """K-92: süresinde teslim edilmeyen ya da teslim edilemeyen WhatsApp bildirimini SMS ile yineler."""
    from app.services import customer_alerts

    return customer_alerts.run_fallbacks(db, now)


def submit_uetds(db: Session, now: datetime) -> int:
    """K-94: alıştan `uetds_submit_before_minutes` dakika önce U-ETDS bildirimi; değişiklik ve iptal bildirimi."""
    from app.services import uetds

    return uetds.submit_due(db, now)


def alarm_unassigned_legs(db: Session, now: datetime) -> int:
    """K-94: alıştan `unassigned_alarm_hours` saat önce hâlâ sürücüsüz iş için bacak başına bir alarm."""
    from app.services import uetds

    return uetds.alarm_unassigned(db, now)


def watch_operations(db: Session, now: datetime) -> int:
    """K-101: gecikme, bitirilmeyen yolculuk, şoförsüz iş, rötar çakışması ve yeni iş uyarıları."""
    from app.services import ops_watch

    return ops_watch.run(db, now)


def send_daily_plans(db: Session, now: datetime) -> int:
    """K-63: akşam, ertesi gün işi olan sürücüye özet."""
    return driver_tools.send_daily_plans(db, now)


ALL_JOBS = (
    purge_flight_data,
    purge_passenger_identities,
    refresh_exchange_rate,
    expire_documents,
    cancel_unpaid_bookings,
    purge_otp_challenges,
    expire_dispatch_offers,
    refresh_flights,
    mark_stuck_refunds_unknown,
    send_driver_cards,
    send_daily_plans,
    whatsapp_sms_fallback,
    submit_uetds,
    alarm_unassigned_legs,
    match_empty_legs,
    warn_expiring_documents,
    watch_operations,
)
