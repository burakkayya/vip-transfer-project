"""K-92 destek hatları: müşteri destek hattı (telefon, WhatsApp) ve sürücüler için operasyon hattı.

Numaralar admin Ayarlar'dan girilir (system_settings). Boş kanal istemcilerde gösterilmez.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.config import get_settings
from app.services import system_settings


@dataclass(frozen=True)
class SupportLines:
    phone: str | None
    whatsapp: str | None
    hours: str | None  # None: 7/24

    @property
    def any(self) -> bool:
        return bool(self.phone or self.whatsapp)


def _val(db: Session, key: str) -> str | None:
    value = system_settings.get(db, key)
    return value.strip() or None if isinstance(value, str) else None


def customer_lines(db: Session) -> SupportLines:
    return SupportLines(_val(db, "support_phone"), _val(db, "support_whatsapp"), _val(db, "support_hours"))


def driver_lines(db: Session) -> SupportLines:
    return SupportLines(_val(db, "driver_ops_phone"), _val(db, "driver_ops_whatsapp"), None)


def wa_link(number: str) -> str:
    return "https://wa.me/" + number.lstrip("+")


# Bildirim metinlerinde destek satırı ("Yardım: ...") etiketi.
HELP_LABEL = {
    "tr": "Yardım", "en": "Help", "de": "Hilfe", "ru": "Помощь", "es": "Ayuda", "fr": "Aide", "it": "Assistenza",
    "pt": "Ajuda", "ar": "المساعدة", "zh": "帮助", "ja": "サポート", "ko": "고객 지원",
}


def contact_text(db: Session) -> str:
    """Bildirime yazılacak destek iletişimi: WhatsApp bağlantısı, yoksa telefon, yoksa web sitesi."""
    lines = customer_lines(db)
    if lines.whatsapp:
        return wa_link(lines.whatsapp) + (f" / {lines.phone}" if lines.phone and lines.phone != lines.whatsapp else "")
    if lines.phone:
        return lines.phone
    return get_settings().public_web_url.rstrip("/")


def help_line(db: Session, locale: str) -> str:
    return f"{HELP_LABEL.get(locale, HELP_LABEL['en'])}: {contact_text(db)}"
