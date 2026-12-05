"""K-92 iletişim kanalları: destek hatları, maskeli arama, Netgsm WhatsApp teslim bildirimi."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.api.customer import _own_booking
from app.api.deps import CurrentCustomer, CurrentDriver, DbSession, Now
from app.errors import Conflict, NotFound
from app.models import BookingLeg
from app.services import calls, customer_alerts, support_contacts

log = logging.getLogger(__name__)

public_router = APIRouter(tags=["public"])
customer_router = APIRouter(prefix="/me", tags=["customer"])
driver_router = APIRouter(prefix="/driver", tags=["driver"])
webhook_router = APIRouter(prefix="/webhooks", tags=["webhooks"], include_in_schema=False)


class SupportOut(BaseModel):
    phone: str | None
    whatsapp: str | None
    whatsapp_url: str | None
    # None: 7/24
    hours: str | None


def _support_out(lines: support_contacts.SupportLines) -> SupportOut:
    return SupportOut(phone=lines.phone, whatsapp=lines.whatsapp, hours=lines.hours,
                      whatsapp_url=support_contacts.wa_link(lines.whatsapp) if lines.whatsapp else None)


@public_router.get("/support", response_model=SupportOut)
def customer_support(db: DbSession):
    """Müşteri destek hattı (web, müşteri uygulaması). Girişsiz."""
    return _support_out(support_contacts.customer_lines(db))


@driver_router.get("/support", response_model=SupportOut)
def driver_support(driver: CurrentDriver, db: DbSession):
    """Sürücüler için operasyon hattı (sürücü uygulaması ve paneli)."""
    return _support_out(support_contacts.driver_lines(db))


# --- Maskeli arama ---------------------------------------------------------------------------


class CallIn(BaseModel):
    leg_id: uuid.UUID | None = None


class CallOut(BaseModel):
    status: str  # calling
    leg_id: uuid.UUID


@customer_router.post("/bookings/{code}/call", response_model=CallOut)
def customer_call(code: str, customer: CurrentCustomer, db: DbSession, now: Now, body: CallIn | None = None):
    """Müşteri sürücüsünü arar: santral önce müşterinin telefonunu çalar, açınca sürücüye bağlar."""
    booking = _own_booking(db, customer, code)
    legs = [leg for leg in booking.legs if body is None or body.leg_id is None or leg.id == body.leg_id]
    leg = next((x for x in legs if calls.available(x, now)), None) or next(
        (x for x in legs if x.driver is not None and x.status in calls.CALLABLE), None)
    if leg is None:
        raise Conflict("bu rezervasyonda aranabilecek sürücü yok", code="call_not_allowed")
    calls.start(db, leg, "customer", now)
    db.commit()
    return CallOut(status="calling", leg_id=leg.id)


@driver_router.post("/trips/{leg_id}/call", response_model=CallOut)
def driver_call(leg_id: uuid.UUID, driver: CurrentDriver, db: DbSession, now: Now):
    """Sürücü yolcuyu arar: santral önce sürücünün telefonunu çalar, açınca müşteriye bağlar."""
    leg = db.get(BookingLeg, leg_id)
    if leg is None or leg.driver_id != driver.id:
        raise NotFound("yolculuk bulunamadı")
    calls.start(db, leg, "driver", now)
    db.commit()
    return CallOut(status="calling", leg_id=leg.id)


# --- Netgsm WhatsApp teslim bildirimi ---------------------------------------------------------


@webhook_router.post("/netgsm/whatsapp/{secret}")
async def netgsm_whatsapp_status(secret: str, request: Request, db: DbSession, now: Now):
    """Netgsm portalında tanımlanan bildirim adresi. Adresteki gizli değer yanlışsa 404 (uç var gibi görünmez)."""
    if not customer_alerts.webhook_secret_ok(secret):
        raise NotFound("bulunamadı")
    try:
        payload = await request.json()
    except ValueError:
        return {"ok": True}
    count = customer_alerts.apply_status(db, payload, now)
    db.commit()
    if count:
        log.info("WhatsApp teslim bildirimi: %d ileti güncellendi", count)
    return {"ok": True}


def call_available(leg: BookingLeg, now: datetime) -> bool:
    return calls.available(leg, now)
