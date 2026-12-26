from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, EmailStr, Field

from app import request_context
from app.api.deps import ClientIp, CurrentPrincipal, DbSession
from app.api.schemas import PhoneIn, _locale
from app.config import get_settings
from app.errors import Forbidden, NotFound, Unauthorized
from app.models import AuthSession
from app.models.enums import OtpPurpose, UserKind
from app.providers.sms import get_sms_sender
from app.services import audit, auth, devices, notifications, otp

router = APIRouter(prefix="/auth", tags=["auth"])

_PURPOSES = {"customer": OtpPurpose.CUSTOMER_LOGIN, "driver": OtpPurpose.DRIVER_LOGIN}


# API-09: kimliksiz uçlardaki jeton alanları biçim ve uzunlukla sınırlı. Yenileme jetonu
# oturum kimliği + rastgele + imzadır (107 karakter, eski biçim 64; tokens.new_refresh_token); MFA jetonu kısa bir HS256 JWT (~250 karakter).
_REFRESH_TOKEN_PATTERN = r"^[A-Za-z0-9_-]{16,128}$"
_JWT_PATTERN = r"^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$"
_JWT_MAX = 1024
_LOCALE_MAX = 10  # "tr", "en-US", "zh-Hans" gibi; _locale ilk iki harfi kullanır


class OtpRequestIn(PhoneIn):
    purpose: Literal["customer", "driver"] = "customer"
    locale: str = Field(default="tr", max_length=_LOCALE_MAX)


class OtpRequestOut(BaseModel):
    expires_in: int
    # Yalnızca geliştirme ortamında dolu (SMS konsola yazılırken kod ekranda gösterilir).
    dev_code: str | None = None


class OtpVerifyIn(PhoneIn):
    purpose: Literal["customer", "driver"] = "customer"
    code: str = Field(pattern=r"^[0-9]{4,8}$")
    country_code: str | None = Field(default=None, min_length=2, max_length=2, pattern=r"^[A-Za-z]{2}$")
    locale: str = Field(default="tr", max_length=_LOCALE_MAX)


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    expires_in: int
    token_type: str = "bearer"


class RefreshIn(BaseModel):
    refresh_token: str = Field(pattern=_REFRESH_TOKEN_PATTERN)


class StaffLoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


class StaffLoginOut(BaseModel):
    mfa_token: str
    setup_required: bool
    provisioning_uri: str | None


class StaffMfaIn(BaseModel):
    mfa_token: str = Field(max_length=_JWT_MAX, pattern=_JWT_PATTERN)
    code: str = Field(pattern=r"^[0-9]{6}$")


class MeOut(BaseModel):
    id: str
    kind: str
    roles: list[str]
    password_change_required: bool = False


def _tokens(pair: auth.TokenPair) -> TokenOut:
    return TokenOut(
        access_token=pair.access_token,
        refresh_token=pair.refresh_token,
        expires_in=pair.expires_in,
    )


@router.post("/otp/request", response_model=OtpRequestOut)
def request_otp(body: OtpRequestIn, db: DbSession, ip: ClientIp):
    issued = otp.request_code(
        db,
        get_sms_sender(),
        phone=body.phone,
        purpose=_PURPOSES[body.purpose],
        locale=_locale(body.locale),
        ip=ip,
    )
    db.commit()
    return OtpRequestOut(expires_in=get_settings().otp_ttl_seconds, dev_code=issued.dev_code)


@router.post("/otp/verify", response_model=TokenOut)
def verify_otp(
    body: OtpVerifyIn,
    db: DbSession,
    ip: ClientIp,
    user_agent: Annotated[str | None, Header()] = None,
):
    try:
        otp.verify_code(db, phone=body.phone, purpose=_PURPOSES[body.purpose], code=body.code)
    except Unauthorized:
        db.commit()  # deneme sayısı kalıcı olsun
        raise
    if body.purpose == "customer":
        customer = auth.get_or_create_customer(
            db, body.phone, country_code=body.country_code, locale=_locale(body.locale)
        )
        user = customer.user
    else:
        user = auth.get_or_create_driver_user(db, body.phone)
    # K-90: sürücü web paneli oturumu daha kısa (14 gün); mobil uygulama oturumu jwt_refresh_days.
    web_driver = user.kind is UserKind.DRIVER and request_context.current().app == "web-driver"
    new_device = user.kind is UserKind.DRIVER and devices.is_new_device(db, user, user_agent)
    pair = auth.issue_session(db, user, device_info=user_agent, ip=ip,
                              lifetime_days=get_settings().driver_web_session_days if web_driver else None)
    db.commit()
    if new_device:
        # Giriş zaten tamamlandı; SMS hatası girişi bozmaz.
        devices.alert_new_device(db, get_sms_sender(), user, user_agent, ip)
    return _tokens(pair)


@router.post("/refresh", response_model=TokenOut)
def refresh(body: RefreshIn, db: DbSession, ip: ClientIp):
    try:
        pair = auth.refresh_session(db, body.refresh_token, ip=ip)
    except Unauthorized:
        db.commit()  # AUTH-08: yeniden kullanımda oturum iptali ve denetim kaydı kalıcı olsun
        raise
    db.commit()
    return _tokens(pair)


class LogoutIn(BaseModel):
    # Mobil: bu cihazın push jetonu; hesaptan silinir, çıkıştan sonra bildirim gelmez.
    push_token: str | None = Field(default=None, max_length=255)


@router.post("/logout", status_code=204)
def logout(principal: CurrentPrincipal, db: DbSession, body: LogoutIn | None = None):
    auth.revoke_session(db, principal.session_id)
    if body and body.push_token:
        notifications.release_push_token(db, principal.id, body.push_token)
    db.commit()


class SessionOut(BaseModel):
    id: str
    device: str
    created_at: datetime
    expires_at: datetime
    current: bool


def _own_sessions_only(principal) -> None:
    # Personel oturumu 12 saatlik mutlak ömürlüdür ve ayrı akışlarla yönetilir (parola/2FA sıfırlama).
    if principal.user.kind is UserKind.STAFF:
        raise Forbidden("bu uç müşteri ve sürücü hesapları içindir")


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions(principal: CurrentPrincipal, db: DbSession):
    """K-90: hesabın açık oturumları (cihaz etiketi, açılış ve bitiş zamanı)."""
    _own_sessions_only(principal)
    return devices.list_sessions(db, principal.user, current=principal.session_id)


@router.delete("/sessions/{session_id}", status_code=204)
def revoke_one_session(session_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession, ip: ClientIp):
    _own_sessions_only(principal)
    session = db.get(AuthSession, session_id)
    if session is None or session.user_id != principal.id or session.revoked_at is not None:
        raise NotFound("oturum bulunamadı")
    auth.revoke_session(db, session.id)
    audit.record(db, actor_id=principal.id, action="auth.session_revoked", entity_type="session",
                 entity_id=session.id, ip=ip)
    db.commit()


@router.post("/logout-all", status_code=204)
def logout_all(principal: CurrentPrincipal, db: DbSession, ip: ClientIp):
    """K-90: tüm cihazlardan çıkış (bu oturum dahil); açık yenileme jetonlarının hepsi iptal edilir."""
    _own_sessions_only(principal)
    n = auth.revoke_all_sessions(db, principal.id)
    notifications.release_all_push_tokens(db, principal.id)
    audit.record(db, actor_id=principal.id, action="auth.logout_all", entity_type="user", entity_id=principal.id,
                 changes={"revoked": n}, ip=ip)
    db.commit()


@router.get("/me", response_model=MeOut)
def me(principal: CurrentPrincipal):
    return MeOut(
        id=str(principal.id),
        kind=principal.user.kind.value,
        roles=sorted(principal.user.role_codes),
        password_change_required=principal.user.must_change_password,
    )


@router.post("/staff/login", response_model=StaffLoginOut)
def staff_login(body: StaffLoginIn, db: DbSession, ip: ClientIp):
    try:
        step = auth.staff_login(db, body.email, body.password, ip)
    except Unauthorized:
        db.commit()  # başarısız giriş denetim kaydına yazılsın
        raise
    db.commit()
    return StaffLoginOut(
        mfa_token=step.mfa_token,
        setup_required=step.setup_required,
        provisioning_uri=step.provisioning_uri,
    )


@router.post("/staff/2fa", response_model=TokenOut)
def staff_2fa(
    body: StaffMfaIn,
    db: DbSession,
    ip: ClientIp,
    user_agent: Annotated[str | None, Header()] = None,
):
    try:
        pair = auth.staff_verify_2fa(db, body.mfa_token, body.code, device_info=user_agent, ip=ip)
    except Unauthorized:
        db.commit()
        raise
    db.commit()
    return _tokens(pair)


class StaffPasswordIn(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(min_length=12, max_length=200)


@router.post("/staff/password", status_code=204)
def staff_change_password(body: StaffPasswordIn, principal: CurrentPrincipal, db: DbSession, ip: ClientIp):
    if principal.user.kind is not UserKind.STAFF:
        raise Unauthorized("yalnızca personel")
    auth.change_staff_password(db, principal.user, body.current_password, body.new_password, ip)
    # Parola değişince bu oturum dışındaki tüm oturumlar kapatılır.
    auth.revoke_other_sessions(db, principal.user.id, keep=principal.session_id)
    db.commit()
