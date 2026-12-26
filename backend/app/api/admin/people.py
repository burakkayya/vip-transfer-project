"""Admin: müşteriler (maskeli), KVKK talepleri, personel ve roller, denetim kayıtları
(ekran 14, 16-18)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select

from app.api.admin import common
from app.api.admin.common import Page, page
from app.api.deps import AdminOnly, ClientIp, DbSession, Now, OpsOrSupport, OpsStaff
from app.currency import currency_for_phone
from app.errors import Conflict, DomainError, Forbidden, NotFound
from app.models import AuditLog, AuthSession, Booking, Customer, DataRequest, Role, User
from app.models.enums import (
    DataRequestStatus,
    DataRequestType,
    RoleCode,
    UserKind,
    UserStatus,
)
from app.security.crypto import blind_index, mask_email, mask_phone, normalize_phone
from app.services import audit, auth, data_export, privacy

router = APIRouter(tags=["admin:people"])


def _customer_row(c: Customer, booking_count: int) -> dict:
    return {
        "id": str(c.id),
        "full_name": (c.full_name[:1] + "***") if c.full_name else None,
        "phone": mask_phone(c.user.phone or ""),
        "email": mask_email(c.email) if c.email else None,
        "country_code": c.country_code,
        "locale": c.locale,
        "currency": currency_for_phone(c.user.phone).value,
        "booking_count": booking_count,
        "created_at": c.created_at,
        "deleted": c.deleted_at is not None,
    }


@router.get("/customers")
def list_customers(staff: OpsOrSupport, db: DbSession, p: Annotated[Page, Depends(page)], phone: str | None = None):
    """Telefonla tam eşleşme araması kör indeks üzerinden yapılır; liste maskeli döner."""
    q = select(Customer)
    if phone:
        try:
            normalized = normalize_phone(phone)
        except ValueError as exc:
            raise DomainError(str(exc)) from exc
        q = q.join(User, User.id == Customer.user_id).where(User.phone_hash == blind_index(normalized))
    rows = list(db.scalars(q.order_by(Customer.created_at.desc()).limit(p.limit).offset(p.offset)))
    counts = dict(db.execute(
        select(Booking.customer_id, func.count()).where(Booking.customer_id.in_([c.id for c in rows]))
        .group_by(Booking.customer_id)).all())
    return [_customer_row(c, counts.get(c.id, 0)) for c in rows]


# --- KVKK veri talepleri -----------------------------------------------------


@router.get("/data-requests")
def list_data_requests(staff: OpsOrSupport, db: DbSession, p: Annotated[Page, Depends(page)],
                       status: DataRequestStatus | None = None):
    q = select(DataRequest)
    if status:
        q = q.where(DataRequest.status == status)
    rows = db.scalars(q.order_by(DataRequest.due_at).limit(p.limit).offset(p.offset))
    return [{"id": str(r.id), "customer_id": str(r.customer_id), "request_type": r.request_type.value,
             "status": r.status.value, "note": r.note, "due_at": r.due_at, "completed_at": r.completed_at,
             "created_at": r.created_at} for r in rows]


class DataRequestUpdateIn(BaseModel):
    status: DataRequestStatus
    note: str | None = Field(default=None, max_length=1000)


@router.post("/data-requests/{request_id}")
def update_data_request(request_id: uuid.UUID, body: DataRequestUpdateIn, staff: OpsOrSupport,
                        db: DbSession, ip: ClientIp, now: Now):
    """Silme talebi (PRIV-01, F0-4): kapatmak (tamamlandı/reddedildi) yalnızca admin yetkisidir ve
    "tamamlandı" anonimleştirmeyi aynı işlemde çalıştırır; anonimleştirme yapılamıyorsa talep açık kalır."""
    # K-81: satır kilitlenir; müşterinin aynı anda geri çekmesiyle yarışta geri çekilmiş talep anonimleştirilmez.
    r = db.get(DataRequest, request_id, with_for_update=True, populate_existing=True)
    if r is None:
        raise NotFound("talep bulunamadı")
    # K-81: geri çekme yalnızca müşterinin işlemidir; geri çekilmiş talep personelce yeniden açılmaz.
    if r.status is DataRequestStatus.WITHDRAWN:
        raise Conflict("müşteri bu talebi geri çekti", code="data_request_withdrawn")
    if body.status is DataRequestStatus.WITHDRAWN:
        raise DomainError("talebi yalnızca müşteri geri çekebilir", code="invalid_status")
    closing = body.status in (DataRequestStatus.COMPLETED, DataRequestStatus.REJECTED)
    is_deletion = r.request_type is DataRequestType.DELETE
    if is_deletion and closing and RoleCode.ADMIN.value not in staff.user.role_codes:
        raise Forbidden("silme talebini yalnızca admin kapatabilir")
    if r.completed_at is not None and is_deletion:
        raise Conflict("silme talebi zaten kapatılmış", code="data_request_closed")
    if is_deletion and body.status is DataRequestStatus.COMPLETED:
        c = db.get(Customer, r.customer_id)
        if c is None:
            raise NotFound("müşteri bulunamadı")
        privacy.anonymize_customer(db, c, now)  # aktif rezervasyon varsa Conflict, hiçbir şey yazılmaz
        audit.record(db, actor_id=staff.id, action="customer.anonymize", entity_type="customer", entity_id=c.id,
                     changes={"data_request_id": str(r.id)}, ip=ip)
        # Personel notu da serbest metindir; silinen müşteriye ait talepte kişisel veri tutulmaz.
    else:
        if body.note:
            r.note = body.note
    r.status = body.status
    if closing:
        r.completed_at = now
    audit.record(db, actor_id=staff.id, action="data_request.update", entity_type="data_request",
                 entity_id=r.id, changes={"status": body.status}, ip=ip)
    db.commit()
    return {"ok": True}


@router.post("/customers/{customer_id}/anonymize")
def anonymize_customer(customer_id: uuid.UUID, staff: AdminOnly, db: DbSession, ip: ClientIp, now: Now):
    """Silme talebinin uygulanması: kişisel veriler silinir, rezervasyon ve fatura kayıtları
    vergi mevzuatı gereği saklanır (saklama süreleri hukukçu teyidi bekliyor). Müşterinin açık silme
    talepleri de kapanır. Kapsam: app.services.privacy.anonymize_customer."""
    c = db.get(Customer, customer_id)
    if c is None:
        raise NotFound("müşteri bulunamadı")
    privacy.anonymize_customer(db, c, now)
    audit.record(db, actor_id=staff.id, action="customer.anonymize", entity_type="customer", entity_id=c.id, ip=ip)
    db.commit()
    return {"ok": True}


@router.get("/customers/{customer_id}/export")
def export_customer(customer_id: uuid.UUID, staff: AdminOnly, db: DbSession, ip: ClientIp, now: Now,
                    data_request_id: uuid.UUID | None = None):
    """KVKK m.11 erişim talebi (SEC-DATA-5, K-87): müşterinin kendi verilerinin maskesiz dökümü (JSON).
    Yalnızca admin; her indirme denetim kaydına yazılır. Dosya müşteriye güvenli kanaldan iletilir."""
    c = db.get(Customer, customer_id)
    if c is None:
        raise NotFound("müşteri bulunamadı")
    if c.deleted_at is not None:
        # Anonim müşteride talep edeni doğrulayacak telefon/e-posta kalmaz; döküm kime verileceği belirsizdir.
        raise Conflict("müşterinin verileri silinmiş", code="customer_deleted")
    body = json.dumps(data_export.build_customer_export(db, c, now), ensure_ascii=False, indent=2)
    audit.record(db, actor_id=staff.id, action="customer.export", entity_type="customer", entity_id=c.id, ip=ip,
                 changes={"data_request_id": str(data_request_id)} if data_request_id else None)
    db.commit()
    name = f"getaway-veri-dokumu-{str(c.id)[:8]}-{now:%Y%m%d}.json"
    return Response(body.encode("utf-8"), media_type="application/json; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename={name}", "Cache-Control": "no-store"})


# --- Personel ve roller ------------------------------------------------------


class StaffIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=200)
    roles: list[RoleCode] = Field(min_length=1)


def _staff_row(u: User) -> dict:
    return {"id": str(u.id), "email": u.email, "roles": sorted(u.role_codes), "status": u.status.value,
            "two_factor_enabled": u.two_factor_enabled, "last_login_at": u.last_login_at,
            "must_change_password": u.must_change_password}


@router.get("/users")
def list_staff(staff: AdminOnly, db: DbSession):
    rows = db.scalars(select(User).where(User.kind == UserKind.STAFF).order_by(User.created_at)
                      .limit(common.MAX_LIST))
    return [_staff_row(u) for u in rows]


@router.post("/users", status_code=201)
def create_staff(body: StaffIn, staff: AdminOnly, db: DbSession, ip: ClientIp):
    try:
        u = auth.create_staff_user(db, email=body.email, password=body.password, roles=body.roles,
                                   actor_id=staff.id, ip=ip, must_change_password=True)
    except ValueError as exc:
        raise DomainError(str(exc)) from exc
    db.commit()
    return _staff_row(u)


class StaffUpdateIn(BaseModel):
    roles: list[RoleCode] | None = None
    status: UserStatus | None = None
    reset_2fa: bool = False


@router.patch("/users/{user_id}")
def update_staff(user_id: uuid.UUID, body: StaffUpdateIn, staff: AdminOnly, db: DbSession, ip: ClientIp, now: Now):
    u = db.get(User, user_id)
    if u is None or u.kind is not UserKind.STAFF:
        raise NotFound("kullanıcı bulunamadı")
    if u.id == staff.id and (body.status is UserStatus.DISABLED or (body.roles and RoleCode.ADMIN not in body.roles)):
        raise Conflict("kendi yetkinizi kaldıramazsınız")
    revoke = False
    if body.roles is not None:
        new_roles = list(db.scalars(select(Role).where(Role.code.in_(body.roles))))
        # AUTH-02: rol değişince eski yetkiyle açılmış oturumlar düşer.
        revoke = revoke or {r.code for r in new_roles} != {r.code for r in u.roles}
        u.roles = new_roles
    if body.status is not None:
        u.status = body.status
        if body.status is UserStatus.DISABLED:
            for s in db.scalars(select(AuthSession).where(AuthSession.user_id == u.id, AuthSession.revoked_at.is_(None))):
                s.revoked_at = now
    if body.reset_2fa:
        # AUTH-02: çalınan cihazdaki oturum ve refresh jetonu da kapanır.
        auth.reset_staff_2fa(db, u)
        revoke = True
    revoked = 0
    if revoke:
        # Kendi kaydını düzenleyen admin işlemi yaptığı oturumda kalır; diğer oturumları kapanır.
        revoked = auth.revoke_all_sessions(db, u.id, keep=staff.session_id if u.id == staff.id else None)
    changes = body.model_dump(exclude_unset=True)
    if revoke:
        changes["sessions_revoked"] = revoked
    audit.record(db, actor_id=staff.id, action="staff_user.update", entity_type="user", entity_id=u.id,
                 changes=changes, ip=ip)
    db.commit()
    return _staff_row(u)


class StaffPasswordIn(BaseModel):
    password: str = Field(min_length=12, max_length=200)


@router.post("/users/{user_id}/password", status_code=204)
def reset_staff_password(user_id: uuid.UUID, body: StaffPasswordIn, staff: AdminOnly, db: DbSession, ip: ClientIp):
    """K-106: parolasını unutan ya da geçici parolasının süresi dolan personele yeni geçici parola. 2FA değişmez."""
    u = db.get(User, user_id)
    if u is None or u.kind is not UserKind.STAFF:
        raise NotFound("kullanıcı bulunamadı")
    if u.id == staff.id:
        raise Conflict("kendi parolanızı Hesabım sayfasından değiştirin")
    auth.set_temp_password(db, u, body.password)
    audit.record(db, actor_id=staff.id, action="staff_user.reset_password", entity_type="user", entity_id=u.id, ip=ip)
    db.commit()


# --- Denetim kayıtları -------------------------------------------------------


@router.get("/audit-logs")
def list_audit_logs(
    staff: OpsStaff,
    db: DbSession,
    p: Annotated[Page, Depends(page)],
    actor_id: uuid.UUID | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
):
    q = select(AuditLog)
    if actor_id:
        q = q.where(AuditLog.actor_id == actor_id)
    if action:
        # DB-13: `%` ve `_` joker değil düz karakter (önek araması).
        q = q.where(AuditLog.action.startswith(action, autoescape=True))
    if entity_type:
        q = q.where(AuditLog.entity_type == entity_type)
    if entity_id:
        q = q.where(AuditLog.entity_id == entity_id)
    if date_from:
        q = q.where(AuditLog.created_at >= date_from)
    if date_to:
        q = q.where(AuditLog.created_at < date_to)
    rows = db.scalars(q.order_by(AuditLog.created_at.desc()).limit(p.limit).offset(p.offset))
    return [{"id": str(r.id), "actor_id": str(r.actor_id) if r.actor_id else None, "action": r.action,
             "entity_type": r.entity_type, "entity_id": r.entity_id, "changes": r.changes, "ip": r.ip,
             "created_at": r.created_at} for r in rows]
