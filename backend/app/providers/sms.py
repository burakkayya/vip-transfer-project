"""SMS gönderimi (Netgsm veya Verimor, teknoloji.md)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Protocol

import httpx

from app.config import get_settings
from app.errors import ServiceUnavailable

log = logging.getLogger(__name__)


class SmsSender(Protocol):
    def send(self, phone: str, text: str) -> None: ...


@dataclass
class ConsoleSms:
    """Geliştirme ve test: mesajı loglar ve bellekte tutar (testler kodu buradan okur)."""

    outbox: list[tuple[str, str]] = field(default_factory=list)

    def send(self, phone: str, text: str) -> None:
        self.outbox.append((phone, text))
        # PRIV-02: log toplama sistemine kod ve tam numara gitmez. Geliştirmede kod ekrana
        # API yanıtındaki dev_code ile gelir, testler outbox'tan okur.
        log.warning("SMS (console) -> %s: %d karakterlik mesaj (içerik loglanmaz)", _mask_phone_tail(phone), len(text))


def _mask_phone_tail(phone: str) -> str:
    """Yalnızca son 4 hane kalır: +905321234567 -> ***4567"""
    return "***" + phone[-4:] if len(phone) >= 8 else "***"


@dataclass
class NetgsmSms:
    """Netgsm REST v2 (PRIV-08, 2026-11-29): kimlik bilgisi URL'de değil, Basic Auth başlığında; ileti ve numara JSON
    gövdede (sorgu dizesi loglara düşmez). Biçim Netgsm'in resmi istemcisiyle (@netgsm/sms) aynıdır:
    POST /sms/rest/v2/send {msgheader, encoding, messages: [{msg, no}]} -> {code: "00", jobid}.
    Uluslararası numaralara gönderim yetkisi hesapta açık olmalı (acik_konular.md)."""

    usercode: str
    password: str
    header: str
    url: str = "https://api.netgsm.com.tr/sms/rest/v2/send"

    def send(self, phone: str, text: str) -> None:
        body = {"msgheader": self.header, "encoding": "TR",
                "messages": [{"msg": text, "no": phone.lstrip("+")}]}
        try:
            resp = httpx.post(self.url, json=body, auth=(self.usercode, self.password), timeout=10)
            data = resp.json() if resp.content else {}
        except (httpx.HTTPError, ValueError) as exc:
            raise ServiceUnavailable("SMS gönderilemedi") from exc
        code = str(data.get("code", "")) if isinstance(data, dict) else ""
        if resp.status_code >= 400 or code != "00":
            # Yanıtta yalnızca kod loglanır (numara ve metin yazılmaz).
            log.error("Netgsm hata: http %s, kod %s", resp.status_code, code[:10] or "-")
            raise ServiceUnavailable("SMS gönderilemedi")


@lru_cache
def get_sms_sender() -> SmsSender:
    s = get_settings()
    if s.sms_provider == "netgsm":
        return NetgsmSms(s.netgsm_usercode, s.netgsm_password, s.netgsm_header)
    if s.sms_provider == "console":
        return ConsoleSms()
    raise RuntimeError(f"desteklenmeyen SMS sağlayıcısı: {s.sms_provider}")
