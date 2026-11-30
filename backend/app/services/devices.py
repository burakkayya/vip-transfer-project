"""Oturum cihazları (K-90): cihaz etiketi, yeni cihaz bildirimi ve oturum listesi.

Cihaz, istemcinin User-Agent başlığından türetilen kaba bir etiketle ("Edge, Windows") tanınır; sürüm numarası
etikete girmez, böylece tarayıcı güncellemesi "yeni cihaz" sayılmaz. Etiket güvenlik sinyali değil, bilgilendirmedir:
asıl koruma, girişin SMS koduyla yapılması ve hassas işlemlerin (IBAN) web'den yapılamamasıdır.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuthSession, User
from app.providers.sms import SmsSender
from app.services import audit
from app.services.auth import clean_header_value

log = logging.getLogger(__name__)

# Yeni cihaz sayılması için bakılan geçmiş (bu süreden eski oturumlar "tanınan cihaz" sayılmaz).
KNOWN_DEVICE_DAYS = 180
UNKNOWN = "Bilinmeyen cihaz"
# `sessions.device_info` 255 karakterdir; gelen başlık da aynı uzunlukta etiketlenir (aksi halde ayırt edici parça
# kayıtta kırpılır, istekte kalır ve aynı tarayıcı her girişte yeni cihaz sayılırdı).
_UA_MAX = 255
MAX_LISTED = 50  # oturum listesinde en yeni bu kadar oturum döner

NEW_DEVICE_SMS = ("Getaway: hesabiniza yeni bir cihazdan giris yapildi ({device}). "
                  "Siz degilseniz paneldeki Tum cihazlardan cikis dugmesini kullanin ve destegi arayin.")


def device_label(user_agent: str | None) -> str:
    ua = (user_agent or "")[:_UA_MAX]
    if not ua.strip():
        return UNKNOWN
    low = ua.lower()
    if "android" in low:
        os_name = "Android"
    elif "iphone" in low or "ipad" in low or "cfnetwork" in low or "darwin" in low:
        os_name = "iPhone"
    elif "windows" in low:
        os_name = "Windows"
    elif "macintosh" in low or "mac os" in low:
        os_name = "Mac"
    elif "linux" in low or "x11" in low:
        os_name = "Linux"
    else:
        os_name = ""
    if "okhttp" in low or "cfnetwork" in low or "expo" in low:
        app = "Getaway uygulaması"
    elif "edg/" in low or "edga/" in low or "edgios/" in low:
        app = "Edge"
    elif "opr/" in low or "opera" in low:
        app = "Opera"
    elif "firefox/" in low or "fxios/" in low:
        app = "Firefox"
    elif "chrome/" in low or "crios/" in low:
        app = "Chrome"
    elif "safari/" in low:
        app = "Safari"
    else:
        app = ""
    parts = [p for p in (app, os_name) if p]
    return ", ".join(parts) if parts else UNKNOWN


def is_new_device(db: Session, user: User, user_agent: str | None, *, now: datetime | None = None) -> bool:
    """Kullanıcının daha önce oturumu var ama bu cihaz etiketiyle (son KNOWN_DEVICE_DAYS gün) oturumu yok.
    İlk giriş (hiç oturum yok) yeni cihaz sayılmaz: hesap o anda oluşuyor."""
    now = now or datetime.now(timezone.utc)
    user_agent = clean_header_value(user_agent, _UA_MAX)  # kayıtlı device_info ile aynı normalleştirme
    rows = list(db.scalars(
        select(AuthSession.device_info)
        .where(AuthSession.user_id == user.id, AuthSession.created_at > now - timedelta(days=KNOWN_DEVICE_DAYS))
        .order_by(AuthSession.created_at.desc()).limit(200)
    ))
    if not rows:
        return False
    return device_label(user_agent) not in {device_label(r) for r in rows}


def alert_new_device(db: Session, sms: SmsSender, user: User, user_agent: str | None, ip: str | None) -> bool:
    """Yeni cihaz bildirimini SMS ile gönderir. Gönderim hatası girişi engellemez (hata loglanır). Çağıran
    oturumu commit ettikten sonra çağırır; denetim kaydı bu çağrıda commit edilir."""
    label = device_label(clean_header_value(user_agent, _UA_MAX))
    try:
        sms.send(user.phone, NEW_DEVICE_SMS.format(device=label))
    except Exception:  # noqa: BLE001 — sağlayıcı hatası girişi bozmamalı
        log.warning("yeni cihaz SMS'i gönderilemedi", exc_info=True)
        return False
    audit.record(db, actor_id=user.id, action="auth.new_device_alert", entity_type="user", entity_id=user.id,
                 changes={"device": label}, ip=ip)
    db.commit()
    return True


def list_sessions(db: Session, user: User, *, current: uuid.UUID, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    rows = db.scalars(
        select(AuthSession)
        .where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None), AuthSession.expires_at > now)
        .order_by(AuthSession.created_at.desc()).limit(MAX_LISTED)
    )
    return [{"id": str(s.id), "device": device_label(s.device_info), "created_at": s.created_at,
             "expires_at": s.expires_at, "current": s.id == current} for s in rows]
