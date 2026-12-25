"""Admin: otel/villa partnerleri (K-96). Hesabı yalnızca admin açar ve değiştirir."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import AdminOnly, ClientIp, DbSession, OpsOrFinance
from app.api.partner import ActiveIn, NewPasswordIn, PartnerUserIn, PartnerUserOut
from app.errors import NotFound
from app.models import Partner
from app.models.partner import MANAGER
from app.security.crypto import normalize_email
from app.services import audit, partners

router = APIRouter(tags=["admin:partners"])


class PartnerFields(BaseModel):
    billing_title: str | None = Field(default=None, max_length=200)
    tax_office: str | None = Field(default=None, max_length=100)
    tax_number: str | None = Field(default=None, max_length=20, pattern=r"^[0-9]{10,11}$")
    billing_address: str | None = Field(default=None, max_length=500)


class PartnerIn(PartnerFields):
    name: str = Field(min_length=2, max_length=120)
    kind: Literal["otel", "villa"]
    markup_rate: Decimal = Field(default=Decimal("0.10"), ge=0, le=1, decimal_places=2)
    contact_phone: str = Field(min_length=6, max_length=20)
    contact_email: EmailStr
    manager_name: str = Field(min_length=2, max_length=120)
    manager_email: EmailStr
    manager_password: str = Field(min_length=12, max_length=200)


class PartnerUpdateIn(PartnerFields):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    kind: Literal["otel", "villa"] | None = None
    status: Literal["aktif", "pasif"] | None = None
    markup_rate: Decimal | None = Field(default=None, ge=0, le=1, decimal_places=2)
    contact_phone: str | None = Field(default=None, min_length=6, max_length=20)
    contact_email: EmailStr | None = None


def _out(p: Partner) -> dict:
    return {
        "id": str(p.id), "name": p.name, "kind": p.kind, "status": p.status, "markup_rate": f"{p.markup_rate:.2f}",
        "contact_phone": p.contact_phone, "contact_email": p.contact_email, "billing_title": p.billing_title,
        "tax_office": p.tax_office, "tax_number": p.tax_number, "billing_address": p.billing_address,
        "created_at": p.created_at, "users": [PartnerUserOut.of(m) for m in p.users],
    }


def _partner(db, partner_id: uuid.UUID) -> Partner:
    p = db.get(Partner, partner_id)
    if p is None:
        raise NotFound("partner bulunamadı")
    return p


@router.get("/partners")
def list_partners(staff: OpsOrFinance, db: DbSession):
    return [_out(p) for p in db.scalars(select(Partner).options(selectinload(Partner.users)).order_by(Partner.name))]


@router.post("/partners", status_code=201)
def create_partner(body: PartnerIn, staff: AdminOnly, db: DbSession, ip: ClientIp):
    data = body.model_dump(exclude={"manager_name", "manager_email", "manager_password"})
    data["contact_phone"] = partners.phone_or_error(body.contact_phone)
    data["contact_email"] = normalize_email(body.contact_email)
    partner = Partner(**data)
    db.add(partner)
    db.flush()
    audit.record(db, actor_id=staff.id, action="partner.create", entity_type="partner", entity_id=partner.id,
                 changes={"name": partner.name, "kind": partner.kind, "markup_rate": partner.markup_rate}, ip=ip)
    partners.add_user(db, partner, full_name=body.manager_name, email=body.manager_email,
                      password=body.manager_password, role=MANAGER, actor_id=staff.id, ip=ip)
    db.commit()
    return _out(partner)


@router.patch("/partners/{partner_id}")
def update_partner(partner_id: uuid.UUID, body: PartnerUpdateIn, staff: AdminOnly, db: DbSession, ip: ClientIp):
    partner = _partner(db, partner_id)
    data = body.model_dump(exclude_unset=True)
    required = ("name", "kind", "status", "markup_rate", "contact_phone", "contact_email")
    data = {k: v for k, v in data.items() if v is not None or k not in required}
    if "contact_phone" in data:
        data["contact_phone"] = partners.phone_or_error(data["contact_phone"])
    if "contact_email" in data:
        data["contact_email"] = normalize_email(data["contact_email"])
    status = data.pop("status", None)
    for key, value in data.items():
        setattr(partner, key, value)
    if status is not None:
        partners.set_status(db, partner, status)
    # İletişim ve fatura bilgisi denetim kaydına yazılmaz, yalnızca değiştiği yazılır.
    changes = {k: (v if k in ("name", "kind", "markup_rate") else "değişti") for k, v in data.items()}
    if status is not None:
        changes["status"] = status
    audit.record(db, actor_id=staff.id, action="partner.update", entity_type="partner", entity_id=partner.id,
                 changes=changes, ip=ip)
    db.commit()
    return _out(partner)


@router.post("/partners/{partner_id}/users", response_model=PartnerUserOut, status_code=201)
def add_user(partner_id: uuid.UUID, body: PartnerUserIn, staff: AdminOnly, db: DbSession, ip: ClientIp):
    member = partners.add_user(db, _partner(db, partner_id), full_name=body.full_name, email=body.email,
                               password=body.password, role=body.role, actor_id=staff.id, ip=ip)
    db.commit()
    return PartnerUserOut.of(member)


@router.patch("/partners/{partner_id}/users/{member_id}", response_model=PartnerUserOut)
def update_user(partner_id: uuid.UUID, member_id: uuid.UUID, body: ActiveIn, staff: AdminOnly, db: DbSession,
                ip: ClientIp):
    member = partners.member_of(db, partner_id, member_id)
    partners.set_active(db, member, body.active, actor_id=staff.id, ip=ip)
    db.commit()
    return PartnerUserOut.of(member)


@router.post("/partners/{partner_id}/users/{member_id}/password", status_code=204)
def reset_password(partner_id: uuid.UUID, member_id: uuid.UUID, body: NewPasswordIn, staff: AdminOnly, db: DbSession,
                   ip: ClientIp):
    partners.reset_password(db, partners.member_of(db, partner_id, member_id), body.password, actor_id=staff.id, ip=ip)
    db.commit()
