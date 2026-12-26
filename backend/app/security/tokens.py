"""JWT erişim jetonları ve opak yenileme jetonları.

Erişim jetonu kısa ömürlü JWT'dir ve oturum kimliği (sid) taşır; oturum iptal
edilince jeton da geçersiz olur. Yenileme jetonu rastgele üretilir, veritabanında
yalnızca SHA-256 özeti tutulur ve her kullanımda yenilenir (rotation).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt

from app.config import get_settings

ALGORITHM = "HS256"


class TokenError(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_access_token(user_id: uuid.UUID, session_id: uuid.UUID, kind: str) -> str:
    s = get_settings()
    payload = {
        "sub": str(user_id),
        "sid": str(session_id),
        "kind": kind,
        "typ": "access",
        "iat": _now(),
        "exp": _now() + timedelta(minutes=s.jwt_access_minutes),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm=ALGORITHM)


def create_mfa_token(user_id: uuid.UUID, purpose: str, jti: uuid.UUID) -> str:
    """Parola doğrulandıktan sonra 2FA adımına geçiş için kısa ömürlü jeton.
    `jti` kullanıcı satırında saklanır; jeton tek kullanımlıktır (AUTH-01, AUTH-07)."""
    s = get_settings()
    payload = {
        "sub": str(user_id),
        "jti": str(jti),
        "typ": purpose,  # mfa | mfa_setup
        "iat": _now(),
        "exp": _now() + timedelta(minutes=s.jwt_mfa_minutes),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm=ALGORITHM)


def decode_token(token: str, expected_type: str) -> dict[str, Any]:
    try:
        payload = jwt.decode(token, get_settings().jwt_secret, algorithms=[ALGORITHM])
    except jwt.PyJWTError as exc:
        raise TokenError("geçersiz veya süresi dolmuş jeton") from exc
    if payload.get("typ") != expected_type:
        raise TokenError("jeton türü uyuşmuyor")
    return payload


_SID_LEN = 32  # uuid.hex
_MAC_LEN = 32  # 128 bit


def _refresh_mac(body: str) -> str:
    key = get_settings().jwt_secret.encode()
    return hmac.new(key, b"refresh-token:" + body.encode(), hashlib.sha256).hexdigest()[:_MAC_LEN]


def new_refresh_token(session_id: uuid.UUID) -> str:
    """Oturum kimliği + 256 bit rastgele + imza. İmza, veritabanında özeti kalmamış eski bir jetonun bizim
    ürettiğimiz jeton olduğunu kanıtlar (SEC-AUTH-9)."""
    body = session_id.hex + secrets.token_urlsafe(32)
    return body + _refresh_mac(body)


def refresh_token_session(token: str) -> uuid.UUID | None:
    """İmzası doğru jetonun oturumu; eski biçimdeki, uydurma ya da bozuk jetonda None. Yetki vermez."""
    body, mac = token[:-_MAC_LEN], token[-_MAC_LEN:]
    if len(body) <= _SID_LEN or not token.isascii() or not hmac.compare_digest(mac, _refresh_mac(body)):
        return None
    try:
        return uuid.UUID(hex=body[:_SID_LEN])
    except ValueError:
        return None


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
