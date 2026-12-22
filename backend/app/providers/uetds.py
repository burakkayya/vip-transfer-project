"""K-94 U-ETDS bildirimi (tarifesiz/arızi yolcu taşımacılığı, kurum entegrasyonu).

Bildirim şirketin U-ETDS kurum kullanıcısıyla yapılır; kullanıcı ve parola yalnızca ortam değişkeninden gelir
(`GETAWAY_UETDS_*`). Parola ve kimlik numaraları loga ve hata iletisine yazılmaz.

Sağlayıcılar: `off` (bildirim yok, `get_uetds_provider()` None döner), `fake` (yalnızca testler; bellekte kayıt,
`fail_next` ile hata enjekte edilir) ve `soap` (canlı web servisi, elle kurulan SOAP zarfı + httpx).

Sefer açma (`create`) yinelenirse bakanlıkta iki sefer kalabilir; bu yüzden sonucu ayrıca sınıflanır:
`UetdsUncertain` sefer açılmış olabilir (istek gitti, yanıt alınamadı ya da okunamadı), kendiliğinden yinelenmez;
`UetdsTripLeftOpen` sefer açıldı ama tamamlanamadı ve geri alınamadı, referansı bellidir, önce kapatılır.

Hatalar: `ServiceUnavailable` geçicidir (zaman aşımı, bağlantı hatası, HTTP 5xx/408/429, sunucu kaynaklı SOAP
Fault, okunamayan yanıt), yeniden denenir. `UetdsRejected` kalıcıdır, yeniden denemek düzeltmeden işe yaramaz:
`uetds_rejected` veri hatası (U-ETDS sonucKodu != 0, istemci kaynaklı Client/Sender SOAP Fault), `uetds_config`
diğer 4xx (401/403 kullanıcı, parola ya da tanımsız IP; diğerleri istek biçimi).
"""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET  # yalnızca tür (Element); ayrıştırma defusedxml ile
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol
from xml.sax.saxutils import escape

import httpx
from defusedxml.ElementTree import ParseError as XmlParseError
from defusedxml.ElementTree import fromstring as parse_xml

from app.config import get_settings
from app.errors import DomainError, ServiceUnavailable
from app.localtime import LOCAL_TZ
from app.services.passengers import PassengerInput

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 15

# --- U-ETDS web servis sözleşmesi ----------------------------------------------------------------------------
# DOĞRULANMADI: uetds.uab.gov.tr teknik doküman sayfasına bu ortamdan erişilemedi (bağlantı reddedildi).
# Aşağıdaki ad alanı, işlem ve alan adları U-ETDS yolcu servislerinin bilinen adlandırmasına göre yazıldı;
# Bakanlığın "tarifesiz (arızi) yolcu taşımacılığı kurum entegrasyonu teknik tasarım dokümanı" ile karşılaştırılıp
# gerekirse yalnızca bu blok ve SoapUetdsProvider uyarlanır (docs/acik_konular.md, U-ETDS).
SOAP_NS = "http://uetds.unetws.udhb.gov.tr/"
OP_ADD_TRIP = "seferEkle"
OP_ADD_STAFF = "personelEkle"
OP_ADD_PASSENGER = "yolcuEkle"
OP_UPDATE_TRIP = "seferGuncelle"
OP_CANCEL_TRIP = "seferIptal"
F_WSUSER, F_USER, F_PASSWORD = "wsuser", "kullaniciAdi", "sifre"
F_REF = "uetdsSeferReferansNo"
F_RESULT_CODE, F_RESULT_MSG = "sonucKodu", "sonucMesaji"
TRIP_INPUT = "ariziSeferBilgileriInput"
STAFF_INPUT = "ariziSeferPersonelBilgileriInput"
PASSENGER_INPUT = "ariziSeferYolcuBilgileriInput"
STAFF_DRIVER = "0"  # personel türü: şoför
RESULT_OK = "0"
# ---------------------------------------------------------------------------------------------------------------

_SOAP_ENV = "http://schemas.xmlsoap.org/soap/envelope/"
_TRANSIENT_4XX = frozenset({408, 429})
_NOT_PROCESSED = 429  # 503/408 sayılmaz: aradaki vekil, istek işlendikten sonra da döndürebilir
_NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


class UetdsRejected(DomainError):
    """U-ETDS veriyi reddetti (kalıcı). İleti U-ETDS'nin döndürdüğüdür, kimlik numaraları ayıklanmış."""

    status_code = 422
    code = "uetds_rejected"


class UetdsNotProcessed(ServiceUnavailable):
    """İstek kesinlikle işlenmedi (bağlantı kurulamadı, 429): yinelemek güvenlidir."""


class UetdsUncertain(ServiceUnavailable):
    """Sefer açma isteği gönderildi, sonucu bilinmiyor: yinelemek çift sefer açabilir."""


class UetdsTripLeftOpen(Exception):
    """Sefer açıldı, personel ya da yolcu eklenemedi ve geri alma da başarısız oldu. `error` asıl hatadır."""

    def __init__(self, trip_ref: str, error: Exception):
        super().__init__("U-ETDS'de yarım kalan sefer kapatılamadı")
        self.trip_ref = trip_ref
        self.error = error


@dataclass(frozen=True)
class UetdsTrip:
    departure_at: datetime
    from_place: str
    to_place: str
    plate: str
    driver_first_name: str
    driver_last_name: str
    driver_tc: str
    passengers: list[PassengerInput]
    ref: str  # bacak kimliği (firma sefer no)


class UetdsProvider(Protocol):
    def create(self, trip: UetdsTrip) -> str: ...

    def update(self, trip_ref: str, trip: UetdsTrip) -> None: ...

    def cancel(self, trip_ref: str, reason: str) -> None: ...


@dataclass
class FakeUetdsProvider:
    """Yalnızca otomatik testler: çağrılar bellekte tutulur; `fail_next` bir kez fırlatılır."""

    trips: dict[str, UetdsTrip] = field(default_factory=dict)
    cancelled: dict[str, str] = field(default_factory=dict)
    calls: list[tuple] = field(default_factory=list)
    fail_next: Exception | None = None
    _seq: int = 0

    def _maybe_fail(self) -> None:
        if self.fail_next is not None:
            exc, self.fail_next = self.fail_next, None
            raise exc

    def create(self, trip: UetdsTrip) -> str:
        self._maybe_fail()
        self._seq += 1
        ref = f"FAKE-{self._seq}"
        self.trips[ref] = trip
        self.calls.append(("create", ref, trip))
        return ref

    def update(self, trip_ref: str, trip: UetdsTrip) -> None:
        self._maybe_fail()
        self.trips[trip_ref] = trip
        self.calls.append(("update", trip_ref, trip))

    def cancel(self, trip_ref: str, reason: str) -> None:
        self._maybe_fail()
        self.cancelled[trip_ref] = reason
        self.calls.append(("cancel", trip_ref, reason))


def _xml(fields: dict) -> str:
    out = []
    for key, value in fields.items():
        if isinstance(value, dict):
            out.append(f"<{key}>{_xml(value)}</{key}>")
        elif value is not None:
            out.append(f"<{key}>{escape(str(value))}</{key}>")
    return "".join(out)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _mask(message: str, secrets: list[str]) -> str:
    for s in secrets:
        if s:
            message = message.replace(s, "*" * max(len(s) - 3, 0) + s[-3:])
    return message


@dataclass
class SoapUetdsProvider:
    endpoint: str
    username: str
    password: str
    transport: httpx.BaseTransport | None = None  # testlerde httpx.MockTransport

    def __repr__(self) -> str:  # parola repr'a girmesin
        return f"SoapUetdsProvider(endpoint={self.endpoint!r})"

    # --- zarf ---------------------------------------------------------------------------------------------------
    @staticmethod
    def _envelope(operation: str, params: dict, wsuser: tuple[str, str] | None = None) -> str:
        """SOAP zarfı. Kimlik bilgisi yalnızca gönderim anında `wsuser` ile eklenir; onsuz çıktı güvenle
        incelenebilir (testler, hata ayıklama)."""
        body = {}
        if wsuser is not None:
            body[F_WSUSER] = {F_USER: wsuser[0], F_PASSWORD: wsuser[1]}
        body.update(params)
        return (f'<?xml version="1.0" encoding="UTF-8"?>'
                f'<soapenv:Envelope xmlns:soapenv="{_SOAP_ENV}" xmlns:uet="{SOAP_NS}">'
                f"<soapenv:Header/><soapenv:Body><uet:{operation}>{_xml(body)}</uet:{operation}>"
                f"</soapenv:Body></soapenv:Envelope>")

    @staticmethod
    def _trip_params(trip: UetdsTrip) -> dict:
        local = trip.departure_at.astimezone(LOCAL_TZ)
        return {TRIP_INPUT: {
            "aracPlaka": trip.plate.replace(" ", "").upper(),
            "hareketTarihi": local.strftime("%Y-%m-%d"),
            "hareketSaati": local.strftime("%H:%M"),
            "seferAciklama": f"{trip.from_place} - {trip.to_place}"[:500],
            "firmaSeferNo": trip.ref,
        }}

    @staticmethod
    def _staff_params(trip_ref: str, trip: UetdsTrip) -> dict:
        return {F_REF: trip_ref, STAFF_INPUT: {
            "turKodu": STAFF_DRIVER,
            "uyrukUlke": "TR",
            "tcKimlikPasaportNo": trip.driver_tc,
            "adi": trip.driver_first_name,
            "soyadi": trip.driver_last_name,
        }}

    @staticmethod
    def _passenger_params(trip_ref: str, p: PassengerInput) -> dict:
        return {F_REF: trip_ref, PASSENGER_INPUT: {
            "uyrukUlke": p.nationality,
            "cinsiyet": p.gender,
            "tcKimlikPasaportNo": p.id_number,
            "adi": p.first_name,
            "soyadi": p.last_name,
        }}

    # --- çağrı --------------------------------------------------------------------------------------------------
    @staticmethod
    def _raise_fault(operation: str, root: ET.Element, secrets: list[str]) -> None:
        """SOAP Fault (1.1 faultcode/faultstring, 1.2 Code/Reason). İstemci kaynaklı (Client/Sender) hata veri
        hatasıdır, kalıcı; sunucu kaynaklı hata geçicidir."""
        fault = next((el for el in root.iter() if _local(el.tag) == "Fault"), None)
        if fault is None:
            return
        leaves = [(_local(el.tag), (el.text or "").strip()) for el in fault.iter() if len(el) == 0]
        code = next((t for tag, t in leaves if tag in ("faultcode", "Value") and t), "")
        text = next((t for tag, t in leaves if tag in ("faultstring", "Text") and t), "")
        local_code = code.rsplit(":", 1)[-1]
        if local_code in ("Client", "Sender"):
            log.info("uetds %s: SOAP Fault (%s)", operation, local_code)
            raise UetdsRejected(_mask(text or "U-ETDS isteği reddetti", secrets), code="uetds_rejected",
                                details={"soap_fault": local_code, "operation": operation})
        log.warning("uetds %s: SOAP Fault (%s)", operation, local_code or "?")
        raise ServiceUnavailable("U-ETDS yanıt vermedi")

    def _call(self, operation: str, params: dict, secrets: list[str] = ()) -> dict[str, str]:
        envelope = self._envelope(operation, params, (self.username, self.password))
        headers = {"Content-Type": "text/xml; charset=utf-8", "SOAPAction": f'"{operation}"'}
        try:
            with httpx.Client(transport=self.transport, timeout=TIMEOUT_SECONDS) as client:
                resp = client.post(self.endpoint, content=envelope.encode("utf-8"), headers=headers)
        except httpx.HTTPError as exc:
            log.warning("uetds %s: bağlantı hatası (%s)", operation, type(exc).__name__)
            error = UetdsNotProcessed if isinstance(exc, _NOT_SENT) else ServiceUnavailable
            raise error("U-ETDS yanıt vermedi") from None
        try:
            root = parse_xml(resp.content)
        except XmlParseError:
            root = None
        if root is not None:
            self._raise_fault(operation, root, list(secrets))
        status = resp.status_code
        if status >= 400:
            log.warning("uetds %s: HTTP %s", operation, status)
            if status == _NOT_PROCESSED:
                raise UetdsNotProcessed("U-ETDS yanıt vermedi")
            if status >= 500 or status in _TRANSIENT_4XX:
                raise ServiceUnavailable("U-ETDS yanıt vermedi")
            # 401/403: kullanıcı, parola ya da tanımsız IP; diğer 4xx: istek biçimi. Yeniden denemek düzeltmez.
            reason = "yetki hatası" if status in (401, 403) else "isteği kabul etmedi"
            raise UetdsRejected(f"U-ETDS {reason} (HTTP {status})", code="uetds_config",
                                details={"http_status": status, "operation": operation})
        if root is None:
            log.warning("uetds %s: okunamayan yanıt", operation)
            raise ServiceUnavailable("U-ETDS yanıtı okunamadı")
        result = {_local(el.tag): (el.text or "").strip() for el in root.iter() if len(el) == 0}
        code = result.get(F_RESULT_CODE)
        if code is None:
            log.warning("uetds %s: sonuç kodu yok", operation)
            raise ServiceUnavailable("U-ETDS yanıtı okunamadı")
        if code != RESULT_OK:
            message = _mask(result.get(F_RESULT_MSG) or "U-ETDS kaydı reddetti", list(secrets))
            log.info("uetds %s: reddedildi (kod %s)", operation, code)
            raise UetdsRejected(message, details={"uetds_code": code, "operation": operation})
        log.info("uetds %s: tamam", operation)
        return result

    def create(self, trip: UetdsTrip) -> str:
        secrets = [trip.driver_tc, *(p.id_number for p in trip.passengers)]
        try:
            result = self._call(OP_ADD_TRIP, self._trip_params(trip), secrets)
        except (UetdsRejected, UetdsNotProcessed):
            raise  # sefer açılmadı
        except Exception as exc:
            log.warning("uetds %s: sonuç bilinmiyor (%s)", OP_ADD_TRIP, type(exc).__name__)
            raise UetdsUncertain("U-ETDS yanıt vermedi, sefer açılmış olabilir") from None
        trip_ref = result.get(F_REF) or ""
        if not trip_ref:
            raise UetdsUncertain("U-ETDS sefer referansı dönmedi")
        try:
            self._call(OP_ADD_STAFF, self._staff_params(trip_ref, trip), secrets)
            for p in trip.passengers:
                self._call(OP_ADD_PASSENGER, self._passenger_params(trip_ref, p), secrets)
        except Exception as exc:
            # Yarım kalan sefer geri alınır; alınamazsa referansı çağırana verilir (yeniden açmadan önce kapatılır).
            try:
                self.cancel(trip_ref, "kayıt tamamlanamadı")
            except Exception:  # noqa: BLE001 - asıl hata `error` ile taşınır
                log.warning("uetds: yarım sefer iptal edilemedi")
                raise UetdsTripLeftOpen(trip_ref, exc) from None
            raise
        return trip_ref

    def update(self, trip_ref: str, trip: UetdsTrip) -> None:
        secrets = [trip.driver_tc, *(p.id_number for p in trip.passengers)]
        self._call(OP_UPDATE_TRIP, {F_REF: trip_ref, **self._trip_params(trip)}, secrets)

    def cancel(self, trip_ref: str, reason: str) -> None:
        self._call(OP_CANCEL_TRIP, {F_REF: trip_ref, "iptalAciklama": reason[:500]})


_fake: FakeUetdsProvider | None = None


def reset_fake_uetds() -> FakeUetdsProvider:
    """Testler: `uetds_provider=fake` iken `get_uetds_provider()`ın döndüğü örneği tazeler ve döner."""
    global _fake
    _fake = FakeUetdsProvider()
    return _fake


def get_uetds_provider() -> UetdsProvider | None:
    s = get_settings()
    if s.uetds_provider == "fake":
        return _fake if _fake is not None else reset_fake_uetds()
    if s.uetds_provider == "soap":
        password = s.uetds_password.get_secret_value()
        if not (s.uetds_username and password and s.uetds_endpoint):
            raise RuntimeError("GETAWAY_UETDS_USERNAME, GETAWAY_UETDS_PASSWORD ve GETAWAY_UETDS_ENDPOINT tanımlı olmalı")
        return SoapUetdsProvider(s.uetds_endpoint, s.uetds_username, password)
    return None

