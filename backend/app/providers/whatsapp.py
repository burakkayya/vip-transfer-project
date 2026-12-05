"""WhatsApp şablon iletisi (K-92). Canlıda Netgsm WhatsApp Business API.

Netgsm belgesi (api-docs.netgsm.com.tr/whatsapp): POST {base}/messages/template, Basic Auth, gövde
{to, template, language, components:[{type: body, parameters:[{type: text, parameter_name, text}]}]}.
Başarılı yanıt {status: true, data: {id, status: "sending"}}; teslim sonucu daha sonra portalda tanımlı
bildirim adresine gelir (api/webhooks.py). Numara ve ileti metni loglanmaz.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Protocol

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)

# Meta dil kodları (müşteri dili -> şablon dili).
META_LANGUAGE = {"pt": "pt_PT", "zh": "zh_CN"}


class WhatsAppError(Exception):
    """Gönderim kabul edilmedi (ağ, kimlik, bakiye, şablon onaysız). Çağıran SMS'e düşer."""


class WhatsAppSender(Protocol):
    def send_template(self, phone: str, template: str, language: str, params: dict[str, str]) -> str:
        """Şablonu gönderir, sağlayıcı ileti kimliğini döner. Kabul edilmezse WhatsAppError."""
        ...


def meta_language(locale: str) -> str:
    return META_LANGUAGE.get(locale, locale)


@dataclass
class ConsoleWhatsApp:
    """Geliştirme ve test: gönderimi bellekte tutar. `fail_numbers` içindeki numaralar reddedilir (test)."""

    outbox: list[dict] = field(default_factory=list)
    fail_numbers: set[str] = field(default_factory=set)
    _seq: int = 0

    def send_template(self, phone: str, template: str, language: str, params: dict[str, str]) -> str:
        if phone in self.fail_numbers:
            raise WhatsAppError("console: numara reddedildi")
        self._seq += 1
        message_id = f"console-{uuid.uuid4()}"
        self.outbox.append({"id": message_id, "phone": phone, "template": template, "language": language,
                            "params": dict(params)})
        log.warning("WhatsApp (console) -> ***%s: %s/%s", phone[-4:], template, language)
        return message_id


@dataclass
class NetgsmWhatsApp:
    usercode: str
    password: str
    sender: str = ""
    base_url: str = "https://whatsappapi.netgsm.com.tr/v1/netgsm/whatsapp"

    def send_template(self, phone: str, template: str, language: str, params: dict[str, str]) -> str:
        body: dict = {
            "to": phone.lstrip("+"),
            "template": template,
            "language": language,
            "components": [{"type": "body", "parameters": [
                {"type": "text", "parameter_name": k, "text": v} for k, v in params.items()]}],
        }
        if self.sender:
            body["from"] = self.sender
        try:
            resp = httpx.post(f"{self.base_url}/messages/template", json=body, auth=(self.usercode, self.password),
                              timeout=10)
            data = resp.json() if resp.content else {}
        except (httpx.HTTPError, ValueError) as exc:
            raise WhatsAppError("WhatsApp sağlayıcısına ulaşılamadı") from exc
        if resp.status_code >= 400 or not isinstance(data, dict) or data.get("status") is not True:
            message = str(data.get("message", "")) if isinstance(data, dict) else ""
            log.error("Netgsm WhatsApp hata: http %s, %s", resp.status_code, message[:60] or "-")
            raise WhatsAppError(f"http {resp.status_code}: {message[:120]}")
        message_id = str((data.get("data") or {}).get("id") or "")
        if not message_id:
            raise WhatsAppError("yanıtta ileti kimliği yok")
        return message_id

    def create_template(self, name: str, language: str, body_text: str, examples: dict[str, str]) -> dict:
        """Şablonu Meta onayına gönderir (CLI `whatsapp-templates --create`). Adlandırılmış değişkenler kullanılır."""
        payload = {"template": {
            "name": name, "category": "UTILITY", "language": language, "parameter_format": "NAMED",
            "components": [
                {"type": "BODY", "text": body_text,
                 "example": {"body_text_named_params": [
                     {"param_name": k, "example": v} for k, v in examples.items()]}},
                {"type": "FOOTER", "text": "Getaway Transfers"},
            ]}}
        resp = httpx.post(f"{self.base_url}/template/create", json=payload, auth=(self.usercode, self.password),
                          timeout=20)
        return resp.json() if resp.content else {"status": False, "httpStatus": resp.status_code}


def enabled() -> bool:
    return get_settings().whatsapp_provider != "off"


@lru_cache
def get_whatsapp_sender() -> WhatsAppSender:
    s = get_settings()
    if s.whatsapp_provider == "netgsm":
        return NetgsmWhatsApp(s.netgsm_usercode, s.netgsm_password, s.netgsm_whatsapp_from)
    if s.whatsapp_provider == "console":
        return ConsoleWhatsApp()
    raise RuntimeError("WhatsApp kapalı (GETAWAY_WHATSAPP_PROVIDER=off)")
