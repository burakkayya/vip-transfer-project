"""Oturum yönetimi ve personel girişi (K-21, K-22)."""

from __future__ import annotations

import hmac
import ipaddress
import logging
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import pyotp
import redis
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import Conflict, Forbidden, Unauthorized
from app.models import AuthSession, Customer, Driver, Role, User
from app.models.enums import RoleCode, UserKind, UserStatus
from app.security import tokens
from app.security.crypto import blind_index, normalize_email
from app.security.passwords import hash_password, verify_password
from app.services import audit
from app.currency import currency_for_phone

TOTP_ISSUER = "getawaytransfers.com"

logger = logging.getLogger(__name__)


def ip_bucket(ip: str | None) -> str | None:
    """REV-A-1/REV-A-4: IP tabanlı sayaçların anahtarı. IPv4 tam adres; IPv6 /64 önekine indirilir
    (bir abone genelde tüm /64'ü kullanır, adres değiştirerek sayaç atlatılamasın). IPv4-mapped IPv6
    IPv4 sayılır. IP olmayan değer (ör. test istemcisi, unix soketi) olduğu gibi döner.
    OTP ve personel girişi aynı yardımcıyı kullanır; IP önekleme kuralı yalnızca burada tanımlıdır."""
    if not ip:
        return ip
    try:
        addr = ipaddress.ip_address(ip.strip())
    except ValueError:
        return ip
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            return str(addr.ipv4_mapped)
        return str(ipaddress.IPv6Network((addr, 64), strict=False))
    return str(addr)


_DEVICE_INFO_MAX = 255  # sessions.device_info String(255)


def clean_header_value(value: str | None, max_len: int) -> str | None:
    """API-08: istemci başlığından (User-Agent vb.) gelen değer kolona yazılmadan önce kontrol karakterlerinden
    (CR/LF, NUL, ESC, Unicode satır ayırıcıları) arındırılır ve kolon uzunluğuna kırpılır. Boş kalırsa None."""
    if not value:
        return None
    cleaned = "".join(ch for ch in value if not unicodedata.category(ch).startswith(("C", "Zl", "Zp")))
    return cleaned.strip()[:max_len] or None


def safe_ip(ip: str | None) -> str | None:
    """API-08: kolona yalnızca geçerli IP yazılır (String(45)); IP olmayan değer (test istemcisi, unix soketi,
    bozuk başlık) None olur."""
    if not ip or len(ip) > 64:
        return None
    try:
        return str(ipaddress.ip_address(ip.strip()))
    except ValueError:
        return None


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int
    token_type: str = "bearer"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def issue_session(
    db: Session, user: User, *, device_info: str | None, ip: str | None, lifetime_days: int | None = None
) -> TokenPair:
    s = get_settings()
    session_id = uuid.uuid4()
    refresh = tokens.new_refresh_token(session_id)
    # AUTH-08: personel oturumu mutlak 12 saat (yenileme uzatmaz); müşteri ve sürücü jwt_refresh_days.
    lifetime = (timedelta(hours=s.staff_session_hours) if user.kind in (UserKind.STAFF, UserKind.PARTNER)
                else timedelta(days=lifetime_days or s.jwt_refresh_days))
    session = AuthSession(
        id=session_id,
        user_id=user.id,
        refresh_token_hash=tokens.hash_refresh_token(refresh),
        device_info=clean_header_value(device_info, _DEVICE_INFO_MAX),
        ip=safe_ip(ip),
        expires_at=_now() + lifetime,
    )
    db.add(session)
    user.last_login_at = _now()
    return TokenPair(
        access_token=tokens.create_access_token(user.id, session.id, user.kind.value),
        refresh_token=refresh,
        expires_in=s.jwt_access_minutes * 60,
    )


def _handle_refresh_reuse(db: Session, refresh_token: str, ip: str | None) -> None:
    """AUTH-08: döndürülmüş (eski) jeton tekrar geldi. Tolerans penceresi dışındaysa jeton çalınmış
    sayılır: oturum ailesi (aynı oturum satırı, tüm rotasyonları) iptal edilir ve denetim kaydı yazılır.
    Çağıran, Unauthorized yükseltmeden önce commit etmelidir.

    SEC-AUTH-9: jeton bir önceki nesilden de eskiyse oturumu imzasından bulunur (hırsız birkaç kez yenilemiş olsa
    da asıl cihazın eski jetonu gelince oturum kapanır)."""
    session = db.scalar(
        select(AuthSession).where(AuthSession.previous_refresh_hash == tokens.hash_refresh_token(refresh_token))
        .with_for_update(of=AuthSession)
    )
    if session is None and (session_id := tokens.refresh_token_session(refresh_token)) is not None:
        session = db.scalar(select(AuthSession).where(AuthSession.id == session_id).with_for_update(of=AuthSession))
    if session is None or session.revoked_at is not None:
        return
    now = _now()
    grace = timedelta(seconds=get_settings().refresh_reuse_grace_seconds)
    if session.rotated_at is not None and now - session.rotated_at < grace:
        return  # eşzamanlı meşru yenileme (BFF paralel istekleri): yalnızca bu istek reddedilir
    session.revoked_at = now
    audit.record(db, actor_id=session.user_id, action="security.refresh_reuse", entity_type="session",
                 entity_id=session.id,
                 changes={"user_kind": session.user.kind.value,
                          "rotated_at": session.rotated_at.isoformat() if session.rotated_at else None},
                 ip=ip)


def refresh_session(db: Session, refresh_token: str, *, ip: str | None = None) -> TokenPair:
    token_hash = tokens.hash_refresh_token(refresh_token)
    session = db.scalar(
        select(AuthSession)
        .where(AuthSession.refresh_token_hash == token_hash)
        .with_for_update(of=AuthSession)
    )
    if session is None:
        _handle_refresh_reuse(db, refresh_token, ip)
        raise Unauthorized("oturum geçersiz")
    if session.revoked_at or session.expires_at <= _now():
        raise Unauthorized("oturum geçersiz")
    if session.user.status is not UserStatus.ACTIVE:
        raise Unauthorized("hesap pasif")
    new_refresh = tokens.new_refresh_token(session.id)
    session.previous_refresh_hash = token_hash
    session.rotated_at = _now()
    session.refresh_token_hash = tokens.hash_refresh_token(new_refresh)
    s = get_settings()
    return TokenPair(
        access_token=tokens.create_access_token(session.user_id, session.id, session.user.kind.value),
        refresh_token=new_refresh,
        expires_in=s.jwt_access_minutes * 60,
    )


def revoke_session(db: Session, session_id: uuid.UUID) -> None:
    session = db.get(AuthSession, session_id)
    if session and not session.revoked_at:
        session.revoked_at = _now()


def revoke_other_sessions(db: Session, user_id: uuid.UUID, *, keep: uuid.UUID) -> None:
    for s in db.scalars(select(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None),
                                                  AuthSession.id != keep)):
        s.revoked_at = _now()


def revoke_all_sessions(db: Session, user_id: uuid.UUID, *, keep: uuid.UUID | None = None) -> int:
    """Kullanıcının tüm açık oturumlarını (ve dolayısıyla refresh jetonlarını) iptal eder.
    `keep` verilirse o oturum açık kalır (ör. kendi kaydını düzenleyen admin). İptal sayısını döner."""
    q = select(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
    if keep is not None:
        q = q.where(AuthSession.id != keep)
    n = 0
    for s in db.scalars(q):
        s.revoked_at = _now()
        n += 1
    return n


def reset_staff_2fa(db: Session, user: User) -> None:
    """AUTH-02: 2FA sıfırlanınca sır ve bekleyen MFA durumu silinir; bir sonraki girişte yeni kurulum."""
    user.two_factor_enabled = False
    user.two_factor_secret = None
    user.mfa_jti = None
    user.mfa_attempts = 0
    user.totp_last_step = None


def get_active_session(db: Session, session_id: uuid.UUID) -> AuthSession:
    session = db.get(AuthSession, session_id)
    if session is None or session.revoked_at or session.expires_at <= _now():
        raise Unauthorized("oturum geçersiz")
    if session.user.status is not UserStatus.ACTIVE:
        raise Unauthorized("hesap pasif")
    return session


# --- Müşteri ve sürücü (OTP) -------------------------------------------------


def get_or_create_customer(
    db: Session, phone: str, *, country_code: str | None, locale: str
) -> Customer:
    user = db.scalar(
        select(User).where(User.kind == UserKind.CUSTOMER, User.phone_hash == blind_index(phone))
    )
    if user is None:
        user = User(kind=UserKind.CUSTOMER, phone=phone, phone_hash=blind_index(phone))
        db.add(user)
        db.flush()
    customer = db.scalar(select(Customer).where(Customer.user_id == user.id))
    if customer is None:
        country = country_code.upper() if country_code else None
        customer = Customer(
            user_id=user.id,
            country_code=country,
            locale=locale,
            currency=currency_for_phone(phone),
            verified_at=_now(),
        )
        db.add(customer)
        db.flush()
    if customer.deleted_at is not None:
        raise Forbidden("hesap silinmiş")
    customer.currency = currency_for_phone(phone)  # K-105'ten önce ülke seçiminden yazılmış kayıtlar düzelir
    if customer.verified_at is None:
        # Admin'in eklediği müşteri (K-54) telefonunu ilk SMS kodu girişinde doğrular.
        customer.verified_at = _now()
    return customer


def create_customer_by_staff(
    db: Session,
    phone: str,
    *,
    full_name: str,
    email: str | None,
    country_code: str | None,
    locale: str,
) -> Customer:
    """K-54: uygulamayı kullanmayan müşteri (WhatsApp, telefon) admin tarafından eklenir.
    Telefon doğrulanmamış sayılır (`verified_at` boş); müşteri isterse aynı numarayla SMS koduyla girer."""
    user = db.scalar(
        select(User).where(User.kind == UserKind.CUSTOMER, User.phone_hash == blind_index(phone))
    )
    if user is not None:
        existing = db.scalar(select(Customer).where(Customer.user_id == user.id))
        if existing is not None:
            raise Conflict("bu telefonla kayıtlı müşteri var", code="customer_exists",
                           details={"customer_id": str(existing.id)})
    else:
        user = User(kind=UserKind.CUSTOMER, phone=phone, phone_hash=blind_index(phone))
        db.add(user)
        db.flush()
    country = country_code.upper() if country_code else None
    customer = Customer(
        user_id=user.id,
        full_name=full_name,
        email=email,
        country_code=country,
        locale=locale,
        currency=currency_for_phone(phone),
        verified_at=None,
    )
    db.add(customer)
    db.flush()
    return customer


def get_or_create_driver_user(db: Session, phone: str) -> User:
    user = db.scalar(
        select(User).where(User.kind == UserKind.DRIVER, User.phone_hash == blind_index(phone))
    )
    if user is None:
        user = User(kind=UserKind.DRIVER, phone=phone, phone_hash=blind_index(phone))
        db.add(user)
        db.flush()
    return user


def driver_for_user(db: Session, user_id: uuid.UUID) -> Driver | None:
    return db.scalar(select(Driver).where(Driver.user_id == user_id))


# --- Personel (e-posta + parola + TOTP) ---------------------------------------


def create_staff_user(
    db: Session,
    *,
    email: str,
    password: str,
    roles: list[RoleCode],
    actor_id: uuid.UUID | None,
    ip: str | None = None,
    must_change_password: bool = False,
) -> User:
    email = normalize_email(email)
    if db.scalar(select(User).where(User.email_hash == blind_index(email))):
        raise Forbidden("bu e-posta ile kullanıcı var")
    role_rows = list(db.scalars(select(Role).where(Role.code.in_(roles))))
    if len(role_rows) != len(set(roles)):
        raise ValueError("bilinmeyen rol")
    user = User(
        kind=UserKind.STAFF,
        email=email,
        email_hash=blind_index(email),
        password_hash=hash_password(password),
        roles=role_rows,
        must_change_password=must_change_password,
        temp_password_expires_at=temp_password_expiry() if must_change_password else None,
    )
    db.add(user)
    db.flush()
    audit.record(
        db,
        actor_id=actor_id,
        action="staff_user.create",
        entity_type="user",
        entity_id=user.id,
        changes={"roles": [r.value for r in roles]},
        ip=ip,
    )
    return user


def temp_password_expiry() -> datetime:
    """SEC-WEB-1: başkasının belirlediği geçici parola bu andan sonra girişte kabul edilmez."""
    return _now() + timedelta(days=get_settings().temp_password_days)


def set_temp_password(db: Session, user: User, password: str) -> None:
    """Yeni geçici parola (personel ve otel hesabı): kilit kalkar, açık oturumlar kapanır, ilk girişte değiştirilir."""
    user.password_hash = hash_password(password)
    user.must_change_password = True
    user.temp_password_expires_at = temp_password_expiry()
    user.failed_login_count, user.failed_login_started_at, user.locked_until = 0, None, None
    user.mfa_jti = None  # eski parolayla başlatılmış 2FA adımı tamamlanamaz
    revoke_all_sessions(db, user.id)
    try:  # IP kilidi: eski parolayı deneyip kilitlenen kişi yeni parolayla 15 dakika beklemesin
        r = _login_redis()
        for kind in ("fail", "lock"):
            for key in r.scan_iter(f"staff_login:{kind}:{user.id}:*", count=1000):
                r.delete(key)
    except redis.RedisError:
        logger.warning("staff login lock could not be cleared")


def change_staff_password(db: Session, user: User, current: str, new: str, ip: str | None) -> None:
    """Personel kendi parolasını değiştirir; diğer oturumları kapatılır. SEC-AUTH-8: hatalı mevcut parola giriş
    hatası gibi sayılır (çalınmış oturumla parola tahmini kilide takılır)."""
    now = datetime.now(timezone.utc)
    # 401 değil 403: BFF 401'i süresi dolmuş jeton sanıp yeniler ve isteği tekrarlar (çift sayım, oturum kapanır).
    if _is_locked(user, now) or _ip_locked(user.id, ip):
        raise Forbidden("mevcut parola hatalı", code="wrong_password")
    if not verify_password(user.password_hash, current):
        _register_failure(db, user, now, ip, stage="password_change")
        db.commit()  # sayaç kalıcı olsun (hata yanıtı işlemi geri alır)
        raise Forbidden("mevcut parola hatalı", code="wrong_password")
    if current == new:
        raise Forbidden("yeni parola eskisiyle aynı olamaz", code="same_password")
    user.password_hash = hash_password(new)
    user.must_change_password = False
    user.temp_password_expires_at = None
    audit.record(db, actor_id=user.id, action=f"{user.kind.value}_user.change_password", entity_type="user",
                 entity_id=user.id, ip=ip)


@dataclass(frozen=True)
class StaffLoginStep:
    mfa_token: str
    setup_required: bool
    provisioning_uri: str | None = None


LOGIN_FAILED = "e-posta veya parola hatalı"
_MFA_SESSION_INVALID = "doğrulama oturumu geçersiz, tekrar giriş yapın"


def _is_locked(user: User, now: datetime) -> bool:
    return user.locked_until is not None and user.locked_until > now


# REV-A-4: (hesap, IP öneki) çifti için başarısız deneme sayacı ve kilit Redis'te tutulur (migration
# gerektirmez). Böylece başka bir IP'den yapılan denemeler adminin kendi IP'sinden girişini kilitleyemez.
# Hesap genelindeki DB sayacı (users.failed_login_count) daha yüksek eşikte dağıtık saldırıyı durdurur;
# Redis erişilemezse hesap geneli eski (çift) eşiğe düşer, koruma kaybolmaz.


@lru_cache
def _login_redis() -> redis.Redis:
    s = get_settings()
    return redis.Redis.from_url(s.redis_url, socket_timeout=s.redis_socket_timeout_seconds,
                                socket_connect_timeout=s.redis_socket_timeout_seconds)


def _ip_keys(user_id: uuid.UUID, ip: str | None) -> tuple[str, str]:
    bucket = ip_bucket(ip) or "-"
    return f"staff_login:fail:{user_id}:{bucket}", f"staff_login:lock:{user_id}:{bucket}"


def _ip_locked(user_id: uuid.UUID, ip: str | None) -> bool:
    try:
        return bool(_login_redis().exists(_ip_keys(user_id, ip)[1]))
    except redis.RedisError:
        logger.warning("personel giriş IP kilidi okunamadı (Redis); yalnızca hesap kilidi uygulanıyor")
        return False


def _bump_ip_failures(user_id: uuid.UUID, ip: str | None) -> int | None:
    """Çift sayacını artırır. Pencere ilk hatada başlar (TTL). Redis yoksa None."""
    fail_key, _ = _ip_keys(user_id, ip)
    try:
        pipe = _login_redis().pipeline()
        pipe.set(fail_key, 0, ex=get_settings().staff_login_window_minutes * 60, nx=True)
        pipe.incr(fail_key)  # INCR mevcut TTL'yi korur
        return int(pipe.execute()[1])
    except redis.RedisError:
        logger.warning("personel giriş IP sayacı yazılamadı (Redis); hesap geneli düşük eşikte")
        return None


def _lock_ip(user_id: uuid.UUID, ip: str | None) -> bool:
    fail_key, lock_key = _ip_keys(user_id, ip)
    try:
        pipe = _login_redis().pipeline()
        pipe.set(lock_key, 1, ex=get_settings().staff_lockout_minutes * 60)
        pipe.delete(fail_key)
        pipe.execute()
        return True
    except redis.RedisError:
        return False


def clear_ip_failures(user_id: uuid.UUID, ip: str | None) -> None:
    try:
        _login_redis().delete(_ip_keys(user_id, ip)[0])
    except redis.RedisError:
        pass


def _register_failure(db: Session, user: User, now: datetime, ip: str | None, *, stage: str) -> None:
    """AUTH-01 / REV-A-4: parola ve TOTP hataları hem (hesap, IP öneki) çift sayacına hem hesap genelindeki
    sayaca yazılır. Çift eşiği aşılırsa yalnızca o IP öneki için hesap geçici kilitlenir; hesap genelindeki
    eşik aşılırsa hesap her yerden kilitlenir. Kilit bilgisi yalnızca denetim kaydına gider, yanıta yansımaz."""
    s = get_settings()
    started = user.failed_login_started_at
    if started is None or now - started >= timedelta(minutes=s.staff_login_window_minutes):
        user.failed_login_count = 0
        user.failed_login_started_at = now
    user.failed_login_count = (user.failed_login_count or 0) + 1
    ip_failures = _bump_ip_failures(user.id, ip)
    prefix = user.kind.value  # staff ya da partner (K-96)
    action = prefix + {"password": ".login_failed", "password_change": ".password_change_failed"}.get(
        stage, ".2fa_failed")
    audit.record(db, actor_id=user.id, action=action, entity_type="user", entity_id=user.id,
                 changes={"failures": user.failed_login_count, "ip_failures": ip_failures}, ip=ip)
    account_limit = s.staff_login_account_max_failures if ip_failures is not None else s.staff_login_max_failures
    if user.failed_login_count >= account_limit:
        audit.record(db, actor_id=user.id, action=f"{prefix}.locked", entity_type="user", entity_id=user.id,
                     changes={"failures": user.failed_login_count, "minutes": s.staff_lockout_minutes,
                              "stage": stage, "scope": "account"}, ip=ip)
        user.locked_until = now + timedelta(minutes=s.staff_lockout_minutes)
        user.failed_login_count = 0
        user.failed_login_started_at = None
        user.mfa_jti = None
        user.mfa_attempts = 0
        clear_ip_failures(user.id, ip)
        return
    if ip_failures is not None and ip_failures >= s.staff_login_max_failures and _lock_ip(user.id, ip):
        audit.record(db, actor_id=user.id, action=f"{prefix}.locked", entity_type="user", entity_id=user.id,
                     changes={"failures": ip_failures, "minutes": s.staff_lockout_minutes,
                              "stage": stage, "scope": "ip"}, ip=ip)
        if stage != "password":
            # TOTP aşamasında kilitlenen IP parolayı biliyor: elindeki MFA jetonu da düşer.
            user.mfa_jti = None
            user.mfa_attempts = 0


def _match_totp_step(secret: str, code: str, now: datetime) -> int | None:
    """valid_window=1 ile eşleşen TOTP zaman adımını döner (tekrar kullanım denetimi için)."""
    totp = pyotp.TOTP(secret)
    base = totp.timecode(now)
    matched = None
    for step in (base - 1, base, base + 1):
        if hmac.compare_digest(totp.generate_otp(step).encode(), code.encode()):
            matched = step
    return matched


def password_step(db: Session, kind: UserKind, email: str, password: str, ip: str | None) -> User:
    """E-posta ve parola denetimi (personel ve otel paneli, K-96); kaba kuvvet sayaçları burada işler."""
    now = _now()
    prefix = kind.value
    email = normalize_email(email)
    # REV-A-4: argon2 (yavaş) satır kilidi DIŞINDA çalışır; aksi halde paralel denemeler satır kilidinde
    # kuyruk oluşturup hesabın girişini (ve bağlantı havuzunu) kilitler.
    candidate = db.scalar(
        select(User).where(User.kind == kind, User.email_hash == blind_index(email))
    )
    checked_hash = candidate.password_hash if candidate else None
    # Parola her durumda doğrulanır; hesap yoksa sahte özet hesaplanır (kilitli/olmayan hesap yanıt
    # süresinden ayırt edilmesin).
    ok = verify_password(checked_hash, password)
    if candidate is None:
        audit.record(db, actor_id=None, action=f"{prefix}.login_failed", entity_type="user", entity_id=None, ip=ip)
        raise Unauthorized(LOGIN_FAILED)
    # Sayaç güncellemesi için kısa satır kilidi: paralel denemeler sayacı atlatamasın.
    user = db.scalar(
        select(User).where(User.id == candidate.id).with_for_update(of=User)
        .execution_options(populate_existing=True)
    )
    if user is None:
        audit.record(db, actor_id=None, action=f"{prefix}.login_failed", entity_type="user", entity_id=None, ip=ip)
        raise Unauthorized(LOGIN_FAILED)
    if user.password_hash != checked_hash:
        ok = False  # doğrulama ile kilit arasında parola değişti: eski parola kabul edilmez
    account_locked = _is_locked(user, now)
    if account_locked or _ip_locked(user.id, ip):
        # Kullanıcı numaralandırması olmasın: yanıt yanlış parola ile aynı.
        audit.record(db, actor_id=user.id, action=f"{prefix}.login_blocked", entity_type="user",
                     entity_id=user.id,
                     changes={"reason": "locked", "scope": "account" if account_locked else "ip"}, ip=ip)
        raise Unauthorized(LOGIN_FAILED)
    if not ok or user.status is not UserStatus.ACTIVE:
        _register_failure(db, user, now, ip, stage="password")
        raise Unauthorized(LOGIN_FAILED)
    if user.must_change_password and user.temp_password_expires_at and user.temp_password_expires_at <= now:
        # Parola doğru olduğu için durum açıkça söylenir (hesap yoklamaya yaramaz).
        audit.record(db, actor_id=user.id, action=f"{prefix}.login_blocked", entity_type="user", entity_id=user.id,
                     changes={"reason": "temp_password_expired"}, ip=ip)
        raise Unauthorized("geçici parolanın süresi doldu, yöneticinizden yeni parola isteyin",
                           code="temp_password_expired")
    return user


def staff_login(db: Session, email: str, password: str, ip: str | None) -> StaffLoginStep:
    user = password_step(db, UserKind.STAFF, email, password, ip)
    # Yalnızca son verilen jeton geçerli; öncekiler ve kalan deneme hakları iptal.
    user.mfa_jti = uuid.uuid4()
    user.mfa_attempts = 0
    if user.two_factor_enabled:
        return StaffLoginStep(tokens.create_mfa_token(user.id, "mfa", user.mfa_jti), setup_required=False)
    # İlk giriş: 2FA kurulumu zorunlu (K-22). AUTH-02: her kurulum başlangıcında yeni sır; önceki
    # girişte (ör. parolayı ele geçiren biri tarafından) görülen sır geçersiz olur.
    user.two_factor_secret = pyotp.random_base32()
    user.totp_last_step = None
    uri = pyotp.TOTP(user.two_factor_secret).provisioning_uri(name=user.email, issuer_name=TOTP_ISSUER)
    return StaffLoginStep(
        tokens.create_mfa_token(user.id, "mfa_setup", user.mfa_jti), setup_required=True, provisioning_uri=uri
    )


def staff_verify_2fa(
    db: Session, mfa_token: str, code: str, *, device_info: str | None, ip: str | None
) -> TokenPair:
    now = _now()
    s = get_settings()
    setup = False
    try:
        payload = tokens.decode_token(mfa_token, "mfa")
    except tokens.TokenError:
        try:
            payload = tokens.decode_token(mfa_token, "mfa_setup")
            setup = True
        except tokens.TokenError as exc:
            raise Unauthorized(_MFA_SESSION_INVALID) from exc
    try:
        user_id = uuid.UUID(payload["sub"])
        jti = uuid.UUID(payload["jti"])
    except (KeyError, TypeError, ValueError) as exc:
        raise Unauthorized(_MFA_SESSION_INVALID) from exc
    user = db.scalar(select(User).where(User.id == user_id).with_for_update(of=User))
    if user is None or user.kind is not UserKind.STAFF or not user.two_factor_secret:
        raise Unauthorized("geçersiz istek")
    # Tek kullanımlık jeton: yalnızca kullanıcıda kayıtlı son jti kabul edilir.
    if user.mfa_jti is None or user.mfa_jti != jti:
        raise Unauthorized(_MFA_SESSION_INVALID)
    # AUTH-02: jeton türü hesabın 2FA durumuyla eşleşmeli (kurulum jetonu yalnızca kurulmamış hesapta).
    if setup == user.two_factor_enabled:
        user.mfa_jti = None
        raise Unauthorized(_MFA_SESSION_INVALID)
    locked = _is_locked(user, now) or _ip_locked(user.id, ip)
    if locked or user.status is not UserStatus.ACTIVE:
        user.mfa_jti = None
        audit.record(db, actor_id=user.id, action="staff.login_blocked", entity_type="user",
                     entity_id=user.id, changes={"reason": "locked" if locked else "inactive"},
                     ip=ip)
        raise Unauthorized(_MFA_SESSION_INVALID)
    step = _match_totp_step(user.two_factor_secret, code, now)
    replay = step is not None and user.totp_last_step is not None and step <= user.totp_last_step
    if step is None or replay:
        user.mfa_attempts = (user.mfa_attempts or 0) + 1
        if user.mfa_attempts >= s.staff_mfa_max_attempts:
            user.mfa_jti = None  # jetonun deneme hakkı bitti
        _register_failure(db, user, now, ip, stage="totp_replay" if replay else "totp")
        raise Unauthorized("doğrulama kodu hatalı", code="totp_invalid")
    user.mfa_jti = None
    user.mfa_attempts = 0
    user.totp_last_step = step
    user.failed_login_count = 0
    user.failed_login_started_at = None
    user.locked_until = None
    clear_ip_failures(user.id, ip)
    if not user.two_factor_enabled:
        user.two_factor_enabled = True
        audit.record(db, actor_id=user.id, action="staff.2fa_enabled", entity_type="user",
                     entity_id=user.id, ip=ip)
    audit.record(db, actor_id=user.id, action="staff.login", entity_type="user",
                 entity_id=user.id, ip=ip)
    return issue_session(db, user, device_info=device_info, ip=ip)


def ensure_roles(db: Session) -> None:
    names = {
        RoleCode.ADMIN: "Tam yetkili yönetici",
        RoleCode.OPERATIONS: "Operasyon",
        RoleCode.ACCOUNTING: "Muhasebe",
        RoleCode.SUPPORT: "Destek",
    }
    existing = {r.code for r in db.scalars(select(Role))}
    for code, name in names.items():
        if code not in existing:
            db.add(Role(code=code, name=name))
    db.flush()
