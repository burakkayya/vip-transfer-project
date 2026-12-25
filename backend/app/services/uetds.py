"""K-94: U-ETDS otomatik bildirimi ve atanmamış iş alarmı (dakikalık görevler, jobs.submit_uetds ve
jobs.alarm_unassigned_legs).

Bildirim: onaylı/atanmış/yolculuktaki rezervasyonun iptal olmayan, sürücü ve aracı atanmış bacağı alıştan
`uetds_submit_before_minutes` dakika önce (varsayılan 120) bildirilir; alış saatinden 6 saat sonrasına kadar
denenir. Günlük kiralamada her gün ayrı bacaktır, ayrı bildirilir.

- Kayıt yoksa `create`. Gönderildikten sonra sürücü değişirse eski sefer iptal edilir ve yenisi açılır (sağlayıcı
  `update` yalnızca sefer bilgisini değiştirir); yalnızca araç değişirse `update`. Kayıt `next_attempt_at` ile
  açıkça yeniden istenirse (ör. saat değişikliği, elle yeniden dene) `update`.
- Rezervasyon ya da bacak iptal edilirse ya da bacağın sürücüsü kaldırılırsa (askıya alma, dispatch.release_driver)
  ilgili yol gönderilmiş kaydı iptal kuyruğuna alır (`queue_cancel`: `status` aynı, `next_attempt_at = now`) ve
  görev `cancel` çağırır → `iptal`. Sürücüsü kaldırılan bacak yeniden atanınca yeni sefer açılır.
- Geçici hata (`ServiceUnavailable`, beklenmeyen hata): `hata`, 5 dk sonra yeniden denenir, alarm `warning`.
  Kalıcı hata (`UetdsRejected`): `hata`, kendiliğinden yeniden denenmez (elle yeniden dene `next_attempt_at`'i
  şimdiye çeker), alarm `error`. Alarm hata dönemi başına birdir (deneme sayısı 0'dan 1'e geçerken ya da red).
- Sürücünün geçerli TC kimlik numarası yoksa sağlayıcı çağrılmaz: `hata`, `last_error = "surucu_tc_eksik"`,
  tek alarm; numara girilince sonraki çalıştırmada kendiliğinden gönderilir. Rezervasyonun yolcu kimlik listesi
  yolcu sayısından kısaysa (0029 öncesi rezervasyon) aynı biçimde `last_error = "yolcu_listesi_eksik"`.
- Çift sefer koruması: sefer açma isteğinin sonucu bilinmiyorsa (`UetdsUncertain`, ya da gönderim sürerken işçi
  çöktü ve kira doldu) kayıt `hata`, `last_error = "sonuc_belirsiz"` olur ve hiçbir yolla kendiliğinden yeniden
  açılmaz (yeni atama, yolcu düzeltmesi ve "yeniden dene" dahil). Personel U-ETDS ekranından bakıp `resolve` ile
  sonucu bildirir: sefer yoksa yeniden açılır, varsa referansı girilir ve o sefer kapatılıp yenisi açılır.
- Yolcu kimliği düzeltilince (`queue_passenger_change`) gönderilmiş sefer kapatılıp yeni listeyle yeniden açılır
  (`driver_id` boşaltılır → `recreate`); alış saati geçmiş bacağın geçerli bildirimine dokunulmaz.
- Hata kaydının bacağı, hatanın alındığı atamadan (`error_driver_id`, `error_vehicle_id`) farklı bir sürücü ya da
  araca atanırsa kayıt yeni bir istek sayılır (sefer varsa yeniden açılır ya da güncellenir, yoksa açılır); aynı
  atamayla alınan kalıcı hata yinelenmez.
- Güncelleme ya da yeniden açma sürerken bacak iptal edilir ya da sürücüsü kaldırılırsa, çağrı reddedilse bile
  kayıt 5 dk sonra iptal kuyruğuna döner (açık sefer kalmasın).
- Görev dakikalık döngüyü kilitlemesin: bir çalıştırma en çok `SUBMIT_BUDGET` sürer, kalan bacaklar sonraki
  dakikaya kalır; her bacağın kirası o bacağa başlanan andan hesaplanır.

Sağlayıcı çağrısı veritabanı işlemi dışında yapılır (K-68 iade deseni): bacak satırı `skip_locked` ile kilitlenip
kayıt bir kira süresiyle (`next_attempt_at = now + LEASE`) sahiplenilir ve commit edilir; çağrıdan sonra kayıt
yeniden kilitlenip sonuç yazılır. Kimlik numaraları ve parola loga, `last_error`'a ve alarm bağlamına yazılmaz
(sağlayıcının hata iletileri maskelidir).
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import Conflict, ServiceUnavailable
from app.models import Booking, BookingLeg, BookingPassenger, Driver, UetdsSubmission
from app.models.enums import BookingStatus, LegStatus
from app.providers.uetds import (
    UetdsProvider,
    UetdsRejected,
    UetdsTrip,
    UetdsTripLeftOpen,
    UetdsUncertain,
    get_uetds_provider,
)
from app.services import incidents, system_settings
from app.services.passengers import PassengerInput, is_valid_tc

log = logging.getLogger(__name__)

SENT, ERROR, CANCELLED = "gonderildi", "hata", "iptal"
ACTIVE_BOOKING = (BookingStatus.CONFIRMED, BookingStatus.ASSIGNED, BookingStatus.IN_PROGRESS)
RETRY_AFTER = timedelta(minutes=5)
# Kira: sağlayıcı çağrısı sürerken kaydı başka çalıştırma almasın. SOAP'ta her istek en çok 15 sn sürer;
# create = sefer + personel + yolcu başına bir istek (+ hata halinde geri alma iptali), recreate bir iptal fazla.
LEASE_MIN = timedelta(minutes=5)
LEASE_PER_CALL = timedelta(seconds=20)
LEASE_MARGIN = timedelta(seconds=60)
SUBMIT_UNTIL_AFTER_PICKUP = timedelta(hours=6)
IN_FLIGHT = "gonderiliyor"  # sefer açma isteği sürerken kaydın yer tutucu iletisi
UNCERTAIN = "sonuc_belirsiz"  # sefer açılmış olabilir; personel sonucu bildirene kadar yeniden açılmaz
DRIVER_TC_MISSING = "surucu_tc_eksik"
PASSENGERS_MISSING = "yolcu_listesi_eksik"
MISSING_DATA = (DRIVER_TC_MISSING, PASSENGERS_MISSING)
# Bir çalıştırmanın en uzun süresi; aşılınca kalan bacaklar sonraki dakikaya kalır (dakikalık diğer görevler
# ve işçi sağlık sınırı beklemesin). Süren çağrı bölünmez: en kötü durumda bütçe + bir bacağın çağrıları.
SUBMIT_BUDGET = timedelta(seconds=40)
CANCEL_REASON = "rezervasyon iptal edildi"
DRIVER_CHANGED_REASON = "sürücü değişti"
RENEWED_REASON = "bildirim yenilendi"

Action = Literal["create", "recreate", "update", "cancel"]
LegUetdsStatus = Literal["kapali", "bekliyor", "gonderildi", "hata", "iptal", "atanmamis"]


def _before(db: Session) -> timedelta:
    return timedelta(minutes=system_settings.get(db, "uetds_submit_before_minutes"))


def due_legs(db: Session, now: datetime) -> list[BookingLeg]:
    """Bildirim penceresindeki bacaklar (kayıt durumuna bakılmaksızın; ne yapılacağına `_plan` karar verir)."""
    return list(db.scalars(
        select(BookingLeg).join(Booking, Booking.id == BookingLeg.booking_id)
        .where(Booking.status.in_(ACTIVE_BOOKING), BookingLeg.status != LegStatus.CANCELLED,
               BookingLeg.driver_id.is_not(None), BookingLeg.vehicle_id.is_not(None),
               BookingLeg.pickup_at <= now + _before(db),
               BookingLeg.pickup_at > now - SUBMIT_UNTIL_AFTER_PICKUP)
        .order_by(BookingLeg.pickup_at)
    ))


def _cancel_queue(db: Session, now: datetime) -> list[uuid.UUID]:
    """İptal edilen ya da sürücüsü kaldırılan bacağın bakanlıkta açık kalan seferi."""
    return list(db.scalars(
        select(UetdsSubmission.booking_leg_id)
        .join(BookingLeg, BookingLeg.id == UetdsSubmission.booking_leg_id)
        .where(UetdsSubmission.trip_ref.is_not(None), UetdsSubmission.status != CANCELLED,
               or_(BookingLeg.status == LegStatus.CANCELLED, BookingLeg.driver_id.is_(None),
                   and_(UetdsSubmission.stale, BookingLeg.pickup_at > now + _before(db))),
               or_(and_(UetdsSubmission.status == SENT,
                        or_(UetdsSubmission.next_attempt_at.is_(None), UetdsSubmission.next_attempt_at <= now)),
                   and_(UetdsSubmission.status == ERROR, UetdsSubmission.next_attempt_at <= now)))
    ))


def _driver_tc_ok(driver: Driver | None) -> bool:
    return driver is not None and bool(driver.national_id) and is_valid_tc(driver.national_id)


def _passengers_ok(leg: BookingLeg) -> bool:
    return len(leg.booking.passengers) == leg.booking.passenger_count


def _missing(leg: BookingLeg) -> str | None:
    """Bildirim için eksik veri kodu (sağlayıcı çağrılmaz) ya da None."""
    if not _driver_tc_ok(leg.driver):
        return DRIVER_TC_MISSING
    if not _passengers_ok(leg):
        return PASSENGERS_MISSING
    return None


def _reassigned_since_error(leg: BookingLeg, sub: UetdsSubmission) -> bool:
    return (sub.error_driver_id, sub.error_vehicle_id) != (leg.driver_id, leg.vehicle_id)


def _is_cancelled(leg: BookingLeg) -> bool:
    # Rezervasyon iptalinde tamamlanmamış bütün bacaklar iptal edilir; tamamlanmış bacağın bildirimi kalır.
    return leg.status is LegStatus.CANCELLED


def _lease(action: Action, passenger_count: int) -> timedelta:
    calls = {"create": 3 + passenger_count, "recreate": 4 + passenger_count}.get(action, 1)
    return max(LEASE_MIN, calls * LEASE_PER_CALL + LEASE_MARGIN)


def _plan(leg: BookingLeg, sub: UetdsSubmission | None, now: datetime, before: timedelta) -> Action | None:
    if _is_cancelled(leg) or leg.driver_id is None:
        # İptal edildi ya da sürücüsü kaldırıldı: bakanlıkta açık kalan sefer kapatılır.
        if sub is None or not sub.trip_ref or sub.status == CANCELLED:
            return None
        if sub.status == SENT and (sub.next_attempt_at is None or sub.next_attempt_at <= now):
            return "cancel"
        if sub.status == ERROR and sub.next_attempt_at is not None and sub.next_attempt_at <= now:
            return "cancel"
        return None
    if sub is not None and sub.stale and sub.trip_ref and sub.status != CANCELLED and leg.pickup_at > now + before:
        # K-102: yolculuk ileri alındı; bildirilmiş eski sefer kapatılır, yenisi vakti gelince açılır.
        return "cancel" if sub.next_attempt_at is not None and sub.next_attempt_at <= now else None
    if (leg.booking.status not in ACTIVE_BOOKING or leg.driver_id is None or leg.vehicle_id is None
            or not now - SUBMIT_UNTIL_AFTER_PICKUP < leg.pickup_at <= now + before):
        return None
    if sub is None:
        return "create"
    if sub.status == CANCELLED:
        return "create"  # sürücüsü kaldırılıp seferi iptal edilen bacak yeniden atandı (iptal bacak buraya gelmez)
    if sub.next_attempt_at is not None and sub.next_attempt_at > now:
        return None  # yeniden deneme beklemesi ya da süren çağrının kirası
    if sub.last_error == UNCERTAIN or (sub.last_error == IN_FLIGHT and not sub.trip_ref):
        return None  # sefer açılmış olabilir: yeniden açmak çift sefer yaratır (IN_FLIGHT'ı _flag_lost_creates çevirir)
    explicit = sub.next_attempt_at is not None
    if sub.status == ERROR and not explicit:
        # Kalıcı hata aynı atamayla kendiliğinden yinelenmez. Yeniden denenir: bacak hatadan sonra başka sürücü ya
        # da araca atandıysa (yeni istek) ya da eksik veri (sürücü TC'si, yolcu listesi) tamamlandıysa.
        if not (_reassigned_since_error(leg, sub)
                or (sub.last_error in MISSING_DATA and _missing(leg) is None)):
            return None
        explicit = True
    if not sub.trip_ref:
        return "create"
    if sub.driver_id != leg.driver_id:
        return "recreate"
    if sub.vehicle_id != leg.vehicle_id or explicit:
        return "update"
    return None


def _split_name(full_name: str) -> tuple[str, str]:
    first, _, last = (full_name or "").strip().rpartition(" ")
    return (first, last) if first else (last, "")


def _trip(leg: BookingLeg) -> UetdsTrip:
    first, last = _split_name(leg.driver.full_name)
    return UetdsTrip(
        departure_at=leg.pickup_at,
        from_place=leg.pickup_region.name,
        to_place=leg.dropoff_region.name,
        plate=leg.vehicle.plate,
        driver_first_name=first,
        driver_last_name=last,
        driver_tc=leg.driver.national_id or "",
        passengers=[PassengerInput(p.first_name, p.last_name, p.nationality, p.gender, p.id_number)
                    for p in leg.booking.passengers],
        ref=str(leg.id),
    )


@dataclass
class _Claim:
    sub_id: uuid.UUID
    booking_id: uuid.UUID
    leg_id: uuid.UUID
    action: Action
    trip_ref: str | None
    trip: UetdsTrip | None
    driver_id: uuid.UUID | None
    vehicle_id: uuid.UUID | None
    prev_attempts: int
    cancel_reason: str


def _alarm(booking_id, leg_id, action: str, error_code: str, level: str) -> None:
    incidents.alarm("uetds_submit_failed", "U-ETDS bildirimi yapılamadı", level=level, kind="provider",
                    booking_id=booking_id, context={"leg_id": leg_id, "operation": action, "error": error_code})


def _claim(db: Session, leg_id: uuid.UUID, now: datetime, before: timedelta,
           lease_from: datetime | None = None) -> _Claim | None:
    """Bacağı kilitler, yapılacak işi yeniden belirler ve kaydı kira süresiyle sahiplenir (commit edilir).
    Kira `lease_from`'dan (bacağa başlanan an) hesaplanır."""
    leg = db.scalar(select(BookingLeg).where(BookingLeg.id == leg_id)
                    .with_for_update(of=BookingLeg, skip_locked=True).execution_options(populate_existing=True))
    if leg is None:  # başka bir çalıştırma ya da iptal işlemi tutuyor; sonraki dakikada
        db.rollback()
        return None
    sub = db.scalar(select(UetdsSubmission).where(UetdsSubmission.booking_leg_id == leg_id)
                    .with_for_update(of=UetdsSubmission).execution_options(populate_existing=True))
    db.expire(leg.booking, ["passengers"])  # gönderilecek liste ve eksik denetimi güncel satırlardan
    action = _plan(leg, sub, now, before)
    if action is None:
        db.commit()
        return None
    if sub is None:
        sub = UetdsSubmission(booking_leg_id=leg.id, status=ERROR, last_error=IN_FLIGHT, attempts=0,
                              driver_id=leg.driver_id, vehicle_id=leg.vehicle_id)
        db.add(sub)
    elif action == "create" and sub.status == CANCELLED:
        # Sürücüsü kaldırılıp seferi kapatılan bacak yeniden atandı: eski (kapalı) sefer referansı bırakılır,
        # kayıt yeni bir ilk gönderim gibi yer tutucuya döner (aksi halde kapalı sefer yeniden iptal edilmeye çalışılır).
        sub.trip_ref, sub.status, sub.last_error, sub.attempts = None, ERROR, IN_FLIGHT, 0
        sub.driver_id, sub.vehicle_id, sub.submitted_at = leg.driver_id, leg.vehicle_id, None
        sub.error_driver_id = sub.error_vehicle_id = None
    prev_attempts, prev_error = sub.attempts or 0, sub.last_error
    reassigned = (action != "cancel" and sub.status == ERROR and prev_error != IN_FLIGHT
                  and _reassigned_since_error(leg, sub))
    missing = _missing(leg) if action in ("create", "recreate") else None
    if reassigned or (prev_error in MISSING_DATA and action in ("create", "recreate") and missing is None):
        # Yeni atama ya da eksik veri tamamlandı: hata dönemi kapandı, sonraki hata yeniden alarm verir.
        prev_attempts = sub.attempts = 0

    if missing is not None:
        sub.status, sub.last_error, sub.next_attempt_at = ERROR, missing, None
        sub.attempts = prev_attempts + 1
        sub.error_driver_id, sub.error_vehicle_id = leg.driver_id, leg.vehicle_id
        if not sub.trip_ref:
            sub.driver_id, sub.vehicle_id = leg.driver_id, leg.vehicle_id
        booking_id = leg.booking_id
        db.commit()
        log.warning("uetds: bildirim için veri eksik (%s), bildirim yapılmadı: leg=%s", missing, leg_id)
        if prev_error != missing or reassigned:
            _alarm(booking_id, leg_id, action, missing, "error")
        return None

    trip = None if action == "cancel" else _trip(leg)
    if action == "create":
        sub.last_error = IN_FLIGHT  # sonuç yazılamadan çökülürse sefer açılmış olabilir (_flag_lost_creates)
    if _is_cancelled(leg):
        cancel_reason = CANCEL_REASON
    else:
        renewed = sub.stale or (action == "recreate" and sub.driver_id is None)
        cancel_reason = RENEWED_REASON if renewed else DRIVER_CHANGED_REASON
    sub.next_attempt_at = (lease_from or now) + _lease(action, len(trip.passengers) if trip else 0)
    db.flush()
    claim = _Claim(sub_id=sub.id, booking_id=leg.booking_id, leg_id=leg.id, action=action, trip_ref=sub.trip_ref,
                   trip=trip, driver_id=leg.driver_id, vehicle_id=leg.vehicle_id, prev_attempts=prev_attempts,
                   cancel_reason=cancel_reason)
    db.commit()
    return claim


def _mark_creating(db: Session, sub_id: uuid.UUID) -> None:
    """Yeniden açmada eski sefer kapandı, yenisi açılmak üzere: çökülürse kapalı sefer yeniden iptal edilmesin ve
    yeni sefer ikinci kez açılmasın."""
    db.execute(update(UetdsSubmission).where(UetdsSubmission.id == sub_id)
               .values(trip_ref=None, status=ERROR, last_error=IN_FLIGHT)
               .execution_options(synchronize_session=False))
    db.commit()


def _identities(passengers) -> list[tuple]:
    return [(p.first_name, p.last_name, p.nationality, p.gender, p.id_number) for p in passengers]


def _passengers_changed(db: Session, claim: _Claim) -> bool:
    """Çağrı sürerken yolcu kimliği düzeltildi ya da alış saati değişti mi (gönderilen bilgi güncel mi)? Süresi dolup
    silinmiş liste değişiklik sayılmaz."""
    if db.scalar(select(BookingLeg.pickup_at).where(BookingLeg.id == claim.leg_id)) != claim.trip.departure_at:
        return True
    rows = db.scalars(select(BookingPassenger).where(BookingPassenger.booking_id == claim.booking_id)
                      .order_by(BookingPassenger.position).execution_options(populate_existing=True)).all()
    return bool(rows) and _identities(rows) != _identities(claim.trip.passengers)


def _process(db: Session, provider: UetdsProvider, leg_id: uuid.UUID, now: datetime, before: timedelta,
             lease_from: datetime | None = None) -> bool:
    claim = _claim(db, leg_id, now, before, lease_from)
    if claim is None:
        return False

    # --- sağlayıcı: açık işlem ve kilit yok ---
    trip_ref, error, left_open = claim.trip_ref, None, False
    try:
        if claim.action == "cancel":
            provider.cancel(trip_ref, claim.cancel_reason)
        elif claim.action == "update":
            provider.update(trip_ref, claim.trip)
        else:
            if claim.action == "recreate":
                provider.cancel(trip_ref, claim.cancel_reason)
                trip_ref = None  # eski sefer kapandı; yenisi açılamazsa kayıt yeniden `create` bekler
                _mark_creating(db, claim.sub_id)
            trip_ref = provider.create(claim.trip)
    except UetdsTripLeftOpen as exc:
        trip_ref, error, left_open = exc.trip_ref, exc.error, True
    except Exception as exc:  # noqa: BLE001 - sonuç kayda yazılır, görev diğer bacaklara devam eder
        error = exc

    sub = db.scalar(select(UetdsSubmission).where(UetdsSubmission.id == claim.sub_id)
                    .with_for_update(of=UetdsSubmission).execution_options(populate_existing=True))
    sub.trip_ref = trip_ref
    if error is None:
        if claim.action == "cancel":
            sub.status = CANCELLED
        else:
            sub.status = SENT
            sub.driver_id, sub.vehicle_id = claim.driver_id, claim.vehicle_id
            if claim.action != "update":
                sub.submitted_at = now
        sub.attempts, sub.last_error, sub.next_attempt_at = 0, None, None
        sub.error_driver_id = sub.error_vehicle_id = None
        sub.stale = False
        if claim.action != "cancel" and claim.trip.departure_at > now and _passengers_changed(db, claim):
            sub.driver_id, sub.next_attempt_at, sub.stale = None, now, True  # eski bilgiyle bildirildi: yeniden açılır
        db.commit()
        log.info("uetds %s: tamam leg=%s", claim.action, claim.leg_id)
        return True

    leg_status, leg_driver = db.execute(select(BookingLeg.status, BookingLeg.driver_id)
                                        .where(BookingLeg.id == claim.leg_id)).one()
    uncertain = isinstance(error, UetdsUncertain)
    if uncertain:
        sub.status, sub.last_error, sub.next_attempt_at = ERROR, UNCERTAIN, None
        sub.attempts = claim.prev_attempts + 1
        sub.driver_id, sub.vehicle_id = claim.driver_id, claim.vehicle_id
        sub.error_driver_id, sub.error_vehicle_id = claim.driver_id, claim.vehicle_id
        db.commit()
        log.warning("uetds %s: sonuç belirsiz, elle kontrol gerekir leg=%s", claim.action, claim.leg_id)
        _alarm(claim.booking_id, claim.leg_id, claim.action, UNCERTAIN, "error")
        return True
    if not sub.trip_ref and leg_status is LegStatus.CANCELLED:
        # İlk gönderim sürerken bacak iptal edildi ve gönderim başarısız: açık sefer yok, yapılacak bir şey kalmadı.
        sub.status, sub.next_attempt_at, sub.attempts = CANCELLED, None, 0
        db.commit()
        return True
    rejected = isinstance(error, UetdsRejected)
    if rejected:
        message, error_code = str(error), error.code
    elif isinstance(error, ServiceUnavailable):
        message, error_code = str(error), getattr(error, "code", "service_unavailable")
    else:
        message, error_code = f"beklenmeyen hata ({type(error).__name__})", "unexpected"
    sub.status = ERROR
    sub.attempts = claim.prev_attempts + 1
    sub.last_error = message[:300]
    # Güncelleme/yeniden açma sürerken bacak iptal edildi ya da sürücüsü kaldırıldı: kuyruktaki iptal reddedilen
    # çağrının sonucuyla silinmesin, açık sefer iptal kuyruğuna döner (iptalin kendisi reddedildiyse beklemez).
    cancel_pending = (claim.action != "cancel" and bool(sub.trip_ref)
                      and (leg_status is LegStatus.CANCELLED or leg_driver is None))
    # Çağrı sürerken yolcu düzeltildiyse red eski listeyedir: yeni listeyle bir kez daha denenir.
    corrected = rejected and claim.action != "cancel" and _passengers_changed(db, claim)
    sub.next_attempt_at = now + RETRY_AFTER if cancel_pending or corrected or not rejected else None
    sub.error_driver_id, sub.error_vehicle_id = claim.driver_id, claim.vehicle_id
    if left_open or (sub.trip_ref and claim.action != "cancel" and claim.trip.departure_at > now
                     and _passengers_changed(db, claim)):
        sub.driver_id = None  # yarım ya da eski yolcu listeli sefer: güncellenmez, kapatılıp yeniden açılır (`recreate`)
    elif not sub.trip_ref:
        sub.driver_id, sub.vehicle_id = claim.driver_id, claim.vehicle_id
    db.commit()
    log.warning("uetds %s başarısız leg=%s (%s)", claim.action, claim.leg_id, type(error).__name__)
    if rejected or claim.prev_attempts == 0:
        _alarm(claim.booking_id, claim.leg_id, claim.action, error_code, "error" if rejected else "warning")
    return True


def _flag_lost_creates(db: Session, now: datetime) -> None:
    """Sefer açma isteği sürerken işçi çöktü (kira doldu, sonuç yazılmadı): sefer açılmış olabilir. Bacak iptal
    edilmiş olsa bile kayıt `sonuc_belirsiz` olur ve bir kez alarm verir."""
    subs = list(db.scalars(select(UetdsSubmission)
                           .where(UetdsSubmission.trip_ref.is_(None), UetdsSubmission.status == ERROR,
                                  UetdsSubmission.last_error == IN_FLIGHT, UetdsSubmission.next_attempt_at <= now)
                           .with_for_update(of=UetdsSubmission, skip_locked=True)
                           .execution_options(populate_existing=True)))
    found = [(s.leg.booking_id, s.booking_leg_id) for s in subs]
    for s in subs:
        s.last_error, s.next_attempt_at, s.attempts = UNCERTAIN, None, (s.attempts or 0) + 1
    db.commit()
    for booking_id, leg_id in found:
        _alarm(booking_id, leg_id, "create", UNCERTAIN, "error")


def submit_due(db: Session, now: datetime, *, budget: timedelta = SUBMIT_BUDGET,
               clock: Callable[[], float] = time.monotonic) -> int:
    """Vadesi gelen bildirimleri yapar, gerekenleri günceller ya da iptal eder. Döner: denenen işlem sayısı.
    `budget` dolunca kalan bacaklar sonraki çalıştırmaya kalır (`clock` saniye döner; testte sahtesi verilir)."""
    provider = get_uetds_provider()
    if provider is None:
        return 0
    started = clock()
    before = _before(db)
    _flag_lost_creates(db, now)
    legs = due_legs(db, now)
    subs = {s.booking_leg_id: s for s in db.scalars(
        select(UetdsSubmission).where(UetdsSubmission.booking_leg_id.in_([leg.id for leg in legs])))} if legs else {}
    # Kilitsiz ön eleme: işi olmayan bacak her dakika kilitlenmesin; karar kilit altında yeniden verilir.
    ids = [leg.id for leg in legs if _plan(leg, subs.get(leg.id), now, before) is not None]
    ids += _cancel_queue(db, now)
    db.commit()
    count = 0
    pending = list(dict.fromkeys(ids))
    for i, leg_id in enumerate(pending):
        elapsed = timedelta(seconds=clock() - started)
        if elapsed >= budget:
            log.warning("uetds: süre bütçesi doldu, %d bacak sonraki çalıştırmaya kaldı", len(pending) - i)
            break
        count += _process(db, provider, leg_id, now, before, lease_from=now + elapsed)
    return count


def queue_cancel(db: Session, legs: list[BookingLeg], now: datetime) -> None:
    """İptal ve sürücü kaldırma yolları: gönderilmiş seferi iptal kuyruğuna alır (görev `cancel` çağırır); hiç
    gönderilmemiş kayıt doğrudan `iptal` olur. Çağıranın işleminde çalışır.

    Kayıt satırı kilitlenir: ilk gönderim sürerken (`IN_FLIGHT`) görev sonucu yazıyorsa onun commit'i beklenir ve
    güncel satır okunur (aksi halde eski okumayla `iptal` yazılır, açılan sefer kapatılmadan kalırdı). Süren sefer
    açma isteğine ve sonucu belirsiz kayda dokunulmaz: sefer açılırsa görev sonraki çalıştırmada iptal eder, belirsiz
    kayıt personel kontrolünü bekler (bakanlıkta açık sefer kalmış olabilir)."""
    leg_ids = [leg.id for leg in legs]
    if not leg_ids:
        return
    for sub in db.scalars(select(UetdsSubmission).where(UetdsSubmission.booking_leg_id.in_(leg_ids),
                                                        UetdsSubmission.status != CANCELLED)
                          .with_for_update(of=UetdsSubmission).execution_options(populate_existing=True)):
        if not sub.trip_ref and sub.last_error in (IN_FLIGHT, UNCERTAIN):
            continue
        sub.attempts = 0  # yeni dönem: iptal hatası yeniden alarm verir
        if sub.trip_ref:
            sub.next_attempt_at = now
        else:
            sub.status, sub.next_attempt_at = CANCELLED, None


def queue_passenger_change(db: Session, booking: Booking, now: datetime) -> bool:
    """Yolcu kimliği düzeltildi (çağıran bacakları kilitler, commit eder): bildirilmiş sefer yeni listeyle yeniden
    açılmak, hatalı bildirim yeniden denenmek üzere kuyruğa alınır. Süren çağrının kirasına (ileri tarihli
    `next_attempt_at`) dokunulmaz; görev bitince listenin değiştiğini kendisi görür (`_passengers_changed`).
    Döner: önceki bildirim yeni listeyle yeniden gönderilecek mi."""
    return _requeue(db, booking.legs, now)


def queue_trip_change(db: Session, leg: BookingLeg, now: datetime) -> bool:
    """K-102: alış saati ya da adres değişti (çağıran bacağı kilitler, commit eder): bildirilmiş sefer kapatılır;
    yeni saat bildirim penceresindeyse hemen, değilse vakti gelince yeniden açılır."""
    return _requeue(db, [leg], now, stale=True)


def _requeue(db: Session, booking_legs, now: datetime, *, stale: bool = False) -> bool:
    legs = {leg.id: leg for leg in booking_legs if leg.status not in (LegStatus.CANCELLED, LegStatus.COMPLETED)}
    if not legs:
        return False
    queued = False
    for sub in db.scalars(select(UetdsSubmission).where(UetdsSubmission.booking_leg_id.in_(list(legs)),
                                                        UetdsSubmission.status != CANCELLED)
                          .with_for_update(of=UetdsSubmission).execution_options(populate_existing=True)):
        if sub.last_error == UNCERTAIN:
            continue
        if sub.status == SENT and legs[sub.booking_leg_id].pickup_at <= now:
            continue  # yolculuk başladı: geçerli bildirim kapatılırsa yenisi kabul edilmeyebilir
        queued = True
        if stale and sub.trip_ref:
            sub.stale = True
        if sub.last_error == IN_FLIGHT or (sub.status == SENT and sub.next_attempt_at is not None
                                           and sub.next_attempt_at > now):
            continue
        if sub.trip_ref:
            sub.driver_id = None  # sağlayıcı güncellemesi yolcuları kapsamaz → `recreate`
        if sub.last_error in MISSING_DATA:
            continue  # eksik veri tamamlanınca kendiliğinden denenir
        if sub.next_attempt_at is None or sub.next_attempt_at <= now:
            sub.next_attempt_at, sub.attempts = now, 0
    return queued


def needs_check(sub: UetdsSubmission | None) -> bool:
    """Personel U-ETDS ekranından bakıp sonucu bildirebilir mi: sonuç belirsiz ya da bilinen sefer reddedildi
    (ör. bakanlıkta zaten kapatılmış) ve bekleyen deneme yok."""
    return (sub is not None and sub.status == ERROR and sub.next_attempt_at is None
            and (sub.last_error == UNCERTAIN or bool(sub.trip_ref)))


def resolve(db: Session, leg_id: uuid.UUID, trip_ref: str | None, now: datetime) -> UetdsSubmission:
    """Personelin U-ETDS ekranında gördüğü sonuç. `trip_ref` verilirse o sefer kapatılıp (yolcuları eksik olabilir)
    yenisi açılır; None ise açık sefer yoktur, yeni sefer açılır. Bacak iptal, sürücüsüz ya da yolculuk bittiyse
    yenisi açılmaz. Biten yolculuğun seferi buradan kapatılmaz (409): kayıt değişmeden personele yönlendirilir.
    Çağıran commit eder."""
    leg = db.scalar(select(BookingLeg).where(BookingLeg.id == leg_id).with_for_update(of=BookingLeg)
                    .execution_options(populate_existing=True))
    sub = db.scalar(select(UetdsSubmission).where(UetdsSubmission.booking_leg_id == leg_id)
                    .with_for_update(of=UetdsSubmission).execution_options(populate_existing=True))
    if leg is None or not needs_check(sub):
        raise Conflict("bu bildirimin elle kontrolü gerekmiyor", code="uetds_not_resolvable")
    closing = _is_cancelled(leg) or leg.driver_id is None
    over = not closing and (leg.status is LegStatus.COMPLETED or leg.booking.status not in ACTIVE_BOOKING
                            or leg.pickup_at <= now - SUBMIT_UNTIL_AFTER_PICKUP)
    if trip_ref is not None:
        if over:
            raise Conflict("yolculuk bitti; seferi U-ETDS ekranından tamamlayın ya da kapatın, sonra kaydı "
                           "'Açık sefer yok' ile kapatın", code="uetds_trip_over")
        if sub.trip_ref and sub.trip_ref != trip_ref:
            raise Conflict("bu bacağın kayıtlı sefer referansı farklı", code="uetds_ref_mismatch")
        if db.scalar(select(UetdsSubmission.id).where(UetdsSubmission.trip_ref == trip_ref,
                                                      UetdsSubmission.id != sub.id).limit(1)):
            raise Conflict("bu referans başka bir işin seferine ait", code="uetds_ref_in_use")
    sub.trip_ref, sub.driver_id, sub.last_error, sub.attempts = trip_ref, None, None, 0
    if trip_ref is None and (closing or over):
        sub.status, sub.next_attempt_at = CANCELLED, None
    else:
        sub.next_attempt_at = now
    return sub


def clear_error_messages(db: Session, booking_ids) -> None:
    """Bakanlığın hata iletisi yolcu adı içerebilir (maskeleme yalnızca kimlik numarasını kapsar): yolcu kimlikleri
    silinirken (süre dolunca ya da müşteri silinince) rezervasyonun kayıtlarındaki ileti boşaltılır; durum kodları
    (yer tutucu, eksik veri) kalır. `booking_ids` liste ya da alt sorgu. Çağıranın işleminde çalışır."""
    db.execute(update(UetdsSubmission)
               .where(UetdsSubmission.booking_leg_id.in_(
                          select(BookingLeg.id).where(BookingLeg.booking_id.in_(booking_ids))),
                      UetdsSubmission.last_error.is_not(None),
                      UetdsSubmission.last_error.not_in((IN_FLIGHT, UNCERTAIN, *MISSING_DATA)))
               .values(last_error=None).execution_options(synchronize_session=False))


def request_retry(db: Session, leg_id: uuid.UUID, now: datetime) -> UetdsSubmission | None:
    """Elle yeniden dene (admin, Görev 5): kayıt sonraki dakikalık çalıştırmada yeniden işlenir; yeni hata dönemi
    başlar (ilk hatada yine alarm). Kayıt yoksa ya da iptal edildiyse None. Çağıran commit eder."""
    sub = db.scalar(select(UetdsSubmission).where(UetdsSubmission.booking_leg_id == leg_id)
                    .with_for_update(of=UetdsSubmission).execution_options(populate_existing=True))
    if sub is None or sub.status == CANCELLED:
        return None
    if sub.last_error == UNCERTAIN:
        raise Conflict("seferin açılıp açılmadığı bilinmiyor; önce U-ETDS ekranından kontrol edin",
                       code="uetds_needs_check")
    sub.next_attempt_at, sub.attempts = now, 0
    return sub


def alarm_unassigned(db: Session, now: datetime) -> int:
    """Onaylı rezervasyonun sürücüsüz bacağı alıştan `unassigned_alarm_hours` saat önce hâlâ atanmamışsa bacak
    başına bir kez alarm (U-ETDS bildirimi sürücü ve araç ister)."""
    hours = timedelta(hours=system_settings.get(db, "unassigned_alarm_hours"))
    legs = list(db.scalars(
        select(BookingLeg).join(Booking, Booking.id == BookingLeg.booking_id)
        .where(Booking.status.in_(ACTIVE_BOOKING), BookingLeg.status != LegStatus.CANCELLED,
               BookingLeg.driver_id.is_(None), BookingLeg.unassigned_alarm_at.is_(None),
               BookingLeg.pickup_at <= now + hours,
               BookingLeg.pickup_at > now - SUBMIT_UNTIL_AFTER_PICKUP)
        .with_for_update(of=BookingLeg, skip_locked=True)
    ))
    found = [(leg.id, leg.booking_id) for leg in legs]
    for leg in legs:
        leg.unassigned_alarm_at = now
    db.commit()
    for leg_id, booking_id in found:
        incidents.alarm("leg_unassigned", "Yaklaşan iş hâlâ atanmamış (U-ETDS bildirimi yapılamaz)", level="error",
                        kind="provider", booking_id=booking_id, context={"leg_id": leg_id})
    return len(found)


def leg_status(db: Session, leg: BookingLeg) -> LegUetdsStatus:
    """Bacağın U-ETDS durumu (admin ekranı, Görev 5)."""
    if get_settings().uetds_provider == "off":
        return "kapali"
    sub = db.scalar(select(UetdsSubmission).where(UetdsSubmission.booking_leg_id == leg.id))
    if sub is not None and sub.status == ERROR and sub.last_error != IN_FLIGHT:
        # Gerçek hata (ör. sürücü kaldırılınca reddedilen iptal) atanmamış görünmesin: hata ve yeniden dene görünür.
        return "hata"
    if not _is_cancelled(leg) and (leg.driver_id is None or leg.vehicle_id is None):
        return "atanmamis"
    if sub is None:
        return "iptal" if _is_cancelled(leg) else "bekliyor"
    if sub.status == ERROR and sub.last_error == IN_FLIGHT:
        return "bekliyor"
    return sub.status  # type: ignore[return-value]

