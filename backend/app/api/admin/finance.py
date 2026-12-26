"""Admin: ödemeler, iadeler, sürücü hakedişleri, faturalar (ekran 11-13)."""

from __future__ import annotations

import csv
import io
import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Body, Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app import packages
from app.api.admin.common import Page, page
from app.api.deps import AdminOnly, ClientIp, DbSession, FinanceStaff, Now
from app.csv_safe import csv_safe
from app.errors import Conflict, NotFound, ServiceUnavailable
from app.models import (
    Booking,
    BookingLeg,
    Driver,
    DriverLedger,
    DriverPayout,
    DriverReceivable,
    Invoice,
    Payment,
    Refund,
)
from app.models.enums import (
    InvoiceStatus,
    LedgerStatus,
    ManualPaymentMethod,
    PaymentStatus,
    PayoutStatus,
    ReceivableStatus,
    RefundStatus,
    RoleCode,
)
from app.providers.payments import get_payment_provider
from app.services import audit, bookings, payments
from app.services.quotes import latest_exchange_rate

router = APIRouter(tags=["admin:finance"])

MAX_REVIEW_ROWS = 200


@router.get("/payments")
def list_payments(staff: FinanceStaff, db: DbSession, p: Annotated[Page, Depends(page)],
                  status: PaymentStatus | None = None):
    q = select(Payment)
    if status:
        q = q.where(Payment.status == status)
    rows = db.scalars(q.order_by(Payment.created_at.desc()).limit(p.limit).offset(p.offset))
    return [
        {"id": str(x.id), "booking_id": str(x.booking_id), "provider": x.provider.value,
         "merchant_oid": x.merchant_oid, "amount": f"{x.amount:.2f}", "currency": x.currency.value,
         "status": x.status.value, "paid_at": x.paid_at, "created_at": x.created_at,
         "refunded": f"{x.refunded_amount:.2f}"}
        for x in rows
    ]


def _refund_out(r: Refund) -> dict:
    return {"id": str(r.id), "payment_id": str(r.payment_id), "amount": f"{r.amount:.2f}",
            "refund_percent": r.refund_percent, "status": r.status.value, "reason": r.reason,
            "provider_ref": r.provider_ref, "created_at": r.created_at,
            "manual": r.payment.provider.value == "elle"}


@router.get("/payments/under-review")
def list_payments_under_review(staff: FinanceStaff, db: DbSession):
    """K-74: tutar ya da para birimi denetimine takılan başarılı bildirimler. Kart çekilmiş olabilir; iadesi
    tamamlanana kadar rezervasyon incelemede bekler (yeni ödeme sayfası açılmaz, otomatik iptal olmaz).
    Liste küçük kalır (yalnızca iadesi tamamlanmamış satırlar), sayfalanmaz; en eski önce."""
    rows = db.execute(
        select(Payment, Booking.booking_code, Booking.status)
        .join(Booking, Booking.id == Payment.booking_id)
        .where(payments.rejected_charge_filter())
        .order_by(Payment.created_at)
        .limit(MAX_REVIEW_ROWS)
    ).all()
    return [
        {"id": str(x.id), "booking_id": str(x.booking_id), "booking_code": code,
         "booking_status": status.value, "merchant_oid": x.merchant_oid,
         "amount": f"{x.amount:.2f}", "currency": x.currency.value, "failure_reason": x.failure_reason,
         "created_at": x.created_at,
         "refunds": [_refund_out(r) for r in sorted(x.refunds, key=lambda r: r.created_at)]}
        for x, code, status in rows
    ]


@router.get("/refunds")
def list_refunds(staff: FinanceStaff, db: DbSession, p: Annotated[Page, Depends(page)],
                 status: RefundStatus | None = None):
    q = select(Refund).options(joinedload(Refund.payment))
    if status:
        q = q.where(Refund.status == status)
    rows = db.scalars(q.order_by(Refund.created_at.desc()).limit(p.limit).offset(p.offset))
    return [_refund_out(r) for r in rows]


class RefundRetryIn(BaseModel):
    # REV-A-6: belirsiz iadede zorunlu açık onay: "PayTR panelinden iadenin gerçekleşmediğini doğruladım".
    reconciled: bool = False


@router.post("/refunds/{refund_id}/retry")
def retry_refund(refund_id: uuid.UUID, staff: FinanceStaff, db: DbSession, ip: ClientIp,
                 body: Annotated[RefundRetryIn | None, Body()] = None):
    """Başarısız iadeyi (muhasebe) ya da mutabakatı yapılmış belirsiz iadeyi (yalnızca admin, `reconciled`)
    aynı kayıt ve referansla sürdürür (BIZ-03, REV-A-6)."""
    reconciled = bool(body and body.reconciled)
    is_admin = RoleCode.ADMIN.value in staff.user.role_codes
    refund, previous = bookings.retry_refund(db, refund_id, get_payment_provider(),
                                             is_admin=is_admin, reconciled=reconciled)
    audit.record(db, actor_id=staff.id, action="refund.retry", entity_type="refund", entity_id=refund.id,
                 changes={"previous": previous, "result": refund.status,
                          "reconciled": reconciled if previous is RefundStatus.UNKNOWN else None}, ip=ip)
    db.commit()
    return {"status": refund.status.value}


class RefundMarkCompletedIn(BaseModel):
    # Açık onay: "PayTR panelinde bu iadenin gerçekleştiğini doğruladım".
    confirmed: bool = False
    reference: str | None = Field(default=None, max_length=100)


@router.post("/refunds/{refund_id}/mark-completed")
def mark_refund_completed(refund_id: uuid.UUID, body: RefundMarkCompletedIn, staff: AdminOnly, db: DbSession,
                          ip: ClientIp):
    """REV-A-6: sağlayıcıda gerçekleşmiş olduğu doğrulanan belirsiz iadeyi, sağlayıcıyı yeniden çağırmadan
    tamamlandı işaretler (yalnızca admin)."""
    if not body.confirmed:
        raise Conflict("iadenin PayTR panelinde gerçekleştiği doğrulanmadan tamamlandı işaretlenemez",
                       code="reconciliation_required")
    refund, previous = bookings.mark_unknown_refund_completed(db, refund_id, reference=body.reference)
    audit.record(db, actor_id=staff.id, action="refund.mark_completed", entity_type="refund", entity_id=refund.id,
                 changes={"previous": previous, "result": refund.status, "reconciled": True,
                          "reference": body.reference}, ip=ip)
    db.commit()
    return {"status": refund.status.value}


# --- Sürücü hakedişleri ------------------------------------------------------


@router.get("/ledger")
def list_ledger(staff: FinanceStaff, db: DbSession, p: Annotated[Page, Depends(page)],
                status: LedgerStatus | None = LedgerStatus.PENDING, driver_id: uuid.UUID | None = None):
    q = select(DriverLedger)
    if status:
        q = q.where(DriverLedger.status == status)
    if driver_id:
        q = q.where(DriverLedger.driver_id == driver_id)
    rows = list(db.scalars(q.order_by(DriverLedger.created_at.desc()).limit(p.limit).offset(p.offset)))
    legs = {leg.id: leg for leg in db.scalars(
        select(BookingLeg).options(joinedload(BookingLeg.booking))
        .where(BookingLeg.id.in_([r.booking_leg_id for r in rows])))}
    return [
        {"id": str(r.id), "driver_id": str(r.driver_id), "leg_id": str(r.booking_leg_id),
         "booking_id": str(legs[r.booking_leg_id].booking_id) if r.booking_leg_id in legs else None,
         "booking_code": legs[r.booking_leg_id].booking.booking_code if r.booking_leg_id in legs else None,
         "in_payout": r.payout_id is not None,
         "gross": f"{r.gross_amount:.2f}", "commission": f"{r.commission_amount:.2f}",
         "net": f"{r.net_amount:.2f}", "currency": r.currency.value,
         "net_try": f"{r.net_amount_try:.2f}" if r.net_amount_try is not None else None,
         "status": r.status.value, "created_at": r.created_at, "kind": r.kind}
        for r in rows
    ]


@router.post("/payouts", status_code=201)
def create_payouts(staff: FinanceStaff, db: DbSession, ip: ClientIp, now: Now):
    """Bekleyen hakedişleri sürücü bazında toplayıp ödeme kayıtları oluşturur.

    Otomatik aktarım (split) sağlayıcıda açılana kadar ödeme banka dosyasıyla
    manuel yapılır (odeme.md, acik_konular.md).
    """
    entries = list(
        db.scalars(
            select(DriverLedger).where(DriverLedger.status == LedgerStatus.PENDING,
                                       DriverLedger.payout_id.is_(None)).with_for_update()
        )
    )
    if any(e.net_amount_try is None for e in entries):
        rate = latest_exchange_rate(db, now)
        if rate is None:
            raise ServiceUnavailable("EUR hakedişleri için TRY kuru girilmeli")
        for e in entries:
            if e.net_amount_try is None:
                e.net_amount_try = (e.net_amount * rate.payout_rate).quantize(Decimal("0.01"))  # K-88
    by_driver: dict[uuid.UUID, list[DriverLedger]] = defaultdict(list)
    for e in entries:
        by_driver[e.driver_id].append(e)
    created = []
    for driver_id, items in by_driver.items():
        payout = DriverPayout(driver_id=driver_id, total_try=sum((i.net_amount_try for i in items), Decimal("0")))
        db.add(payout)
        db.flush()
        for i in items:
            i.payout_id = payout.id
        created.append(payout)
        audit.record(db, actor_id=staff.id, action="payout.create", entity_type="driver_payout",
                     entity_id=payout.id, changes={"total_try": payout.total_try, "entries": len(items)}, ip=ip)
    db.commit()
    return [{"id": str(x.id), "driver_id": str(x.driver_id), "total_try": f"{x.total_try:.2f}"} for x in created]


@router.get("/payouts")
def list_payouts(staff: FinanceStaff, db: DbSession, p: Annotated[Page, Depends(page)],
                 status: PayoutStatus | None = None):
    q = select(DriverPayout)
    if status:
        q = q.where(DriverPayout.status == status)
    rows = db.scalars(q.order_by(DriverPayout.created_at.desc()).limit(p.limit).offset(p.offset))
    return [{"id": str(x.id), "driver_id": str(x.driver_id), "total_try": f"{x.total_try:.2f}",
             "status": x.status.value, "paid_at": x.paid_at, "created_at": x.created_at} for x in rows]


@router.get("/payouts/export.csv")
def export_payouts(staff: FinanceStaff, db: DbSession, ip: ClientIp):
    """Bekleyen ödemeler için banka toplu ödeme dosyası (hakediş dosyası)."""
    rows = db.execute(
        select(DriverPayout, Driver).join(Driver, Driver.id == DriverPayout.driver_id)
        .where(DriverPayout.status == PayoutStatus.PENDING)
    ).all()
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(["odeme_id", "ad_soyad", "iban", "tutar_try", "aciklama"])
    for payout, driver in rows:
        # EXT-01: serbest metin hücreleri (sürücünün girdiği ad, IBAN, açıklama) formül olarak çalışmasın.
        writer.writerow([payout.id, csv_safe(driver.full_name), csv_safe(driver.iban or ""),
                         f"{payout.total_try:.2f}",
                         csv_safe(f"getawaytransfers hakedis {payout.created_at:%Y-%m-%d}")])
    # IBAN içeren dosya indirmek hassas bir erişimdir.
    audit.record(db, actor_id=staff.id, action="payout.export", entity_type="driver_payout",
                 changes={"count": len(rows)}, ip=ip)
    db.commit()
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=hakedis.csv", "Cache-Control": "no-store"})


@router.post("/payouts/{payout_id}/mark-paid")
def mark_payout_paid(payout_id: uuid.UUID, staff: FinanceStaff, db: DbSession, ip: ClientIp, now: Now,
                     provider_ref: str | None = None):
    payout = db.get(DriverPayout, payout_id, with_for_update=True)
    if payout is None:
        raise NotFound("ödeme bulunamadı")
    if payout.status is PayoutStatus.PAID:
        raise Conflict("zaten ödendi")
    payout.status = PayoutStatus.PAID
    payout.paid_at = now
    payout.provider_ref = provider_ref
    for e in db.scalars(select(DriverLedger).where(DriverLedger.payout_id == payout.id)):
        e.status = LedgerStatus.PAID
    audit.record(db, actor_id=staff.id, action="payout.paid", entity_type="driver_payout",
                 entity_id=payout.id, changes={"provider_ref": provider_ref}, ip=ip)
    db.commit()
    return {"ok": True}


# --- Sürücüden alınacaklar (sürücüye nakit işler, 2026-11-29) ----------------------


@router.get("/receivables")
def list_receivables(staff: FinanceStaff, db: DbSession, p: Annotated[Page, Depends(page)],
                     status: ReceivableStatus | None = None, driver_id: uuid.UUID | None = None):
    """Nakit tahsil edilen işlerde sürücünün şirkete ödeyeceği pay. Hakedişten düşülmez."""
    q = select(DriverReceivable, Driver, BookingLeg).join(Driver, Driver.id == DriverReceivable.driver_id)         .join(BookingLeg, BookingLeg.id == DriverReceivable.booking_leg_id).options(joinedload(BookingLeg.booking))
    if status:
        q = q.where(DriverReceivable.status == status)
    if driver_id:
        q = q.where(DriverReceivable.driver_id == driver_id)
    rows = db.execute(q.order_by(DriverReceivable.created_at.desc()).limit(p.limit).offset(p.offset)).all()
    return [
        {"id": str(r.id), "driver_id": str(d.id), "driver_name": d.full_name,
         "booking_id": str(leg.booking_id), "booking_code": leg.booking.booking_code,
         "collected": f"{r.collected_amount:.2f}", "amount": f"{r.amount:.2f}", "currency": r.currency.value,
         "status": r.status.value, "reference": r.reference, "created_at": r.created_at, "closed_at": r.closed_at}
        for r, d, leg in rows
    ]


class ReceivableCloseIn(BaseModel):
    # Dekont, makbuz numarası (BIZ-04 ile aynı ilke: kanıtsız kapatılmaz).
    reference: str = Field(min_length=1, max_length=100)


@router.post("/receivables/{receivable_id}/close")
def close_receivable(receivable_id: uuid.UUID, body: ReceivableCloseIn, staff: FinanceStaff, db: DbSession,
                     ip: ClientIp, now: Now):
    r = db.get(DriverReceivable, receivable_id, with_for_update=True)
    if r is None:
        raise NotFound("kayıt bulunamadı")
    if r.status is not ReceivableStatus.OPEN:
        raise Conflict("bu kayıt açık değil", code="receivable_not_open")
    if not body.reference.strip():
        raise Conflict("dekont veya makbuz numarası yazılmalı", code="payment_reference_required")
    r.status = ReceivableStatus.CLOSED
    r.reference = body.reference.strip()[:100]
    r.closed_at = now
    r.closed_by_id = staff.id
    audit.record(db, actor_id=staff.id, action="receivable.close", entity_type="driver_receivable", entity_id=r.id,
                 changes={"amount": r.amount, "currency": r.currency, "reference": r.reference}, ip=ip)
    db.commit()
    return {"ok": True}


class ReceivableCancelIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


@router.post("/receivables/{receivable_id}/cancel")
def cancel_receivable(receivable_id: uuid.UUID, body: ReceivableCancelIn, staff: FinanceStaff, db: DbSession,
                      ip: ClientIp, now: Now):
    """Nakit alınmadıysa (yolcu ödemeden ayrıldı, kısmi ödeme vb.) alacak gerekçeyle iptal edilir; bitişte açılan
    sürücüye nakit ödeme kaydı iade edildi sayılır ve bekleyen fatura iptal edilir (muhasebe gerekirse elle düzeltir).
    Standart pakette yalnızca alacak kapanır: fatura kartla ödenen kaporanındır, nakit kaydı bütün günleri kapsar."""
    r = db.get(DriverReceivable, receivable_id, with_for_update=True)
    if r is None:
        raise NotFound("kayıt bulunamadı")
    if r.status is not ReceivableStatus.OPEN:
        raise Conflict("bu kayıt açık değil", code="receivable_not_open")
    leg = db.get(BookingLeg, r.booking_leg_id)
    if leg.booking.cash_by_driver:
        payment = db.scalar(select(Payment).where(Payment.booking_id == leg.booking_id,
                                                  Payment.manual_method == ManualPaymentMethod.DRIVER_CASH,
                                                  Payment.status == PaymentStatus.PAID).with_for_update())
        if payment is not None:
            payment.status = PaymentStatus.REFUNDED
            payment.note = f"nakit alınmadı: {body.reason.strip()}"[:500]
        for inv in db.scalars(select(Invoice).where(Invoice.booking_id == leg.booking_id, Invoice.charge_id.is_(None),
                                                    Invoice.status == InvoiceStatus.PENDING)):
            inv.status = InvoiceStatus.CANCELLED
    r.status = ReceivableStatus.CANCELLED
    r.reference = body.reason.strip()[:100]
    r.closed_at = now
    r.closed_by_id = staff.id
    audit.record(db, actor_id=staff.id, action="receivable.cancel", entity_type="driver_receivable", entity_id=r.id,
                 changes={"amount": r.amount, "currency": r.currency, "reason": body.reason.strip()}, ip=ip)
    db.commit()
    return {"ok": True}


# --- Faturalar ---------------------------------------------------------------


@router.get("/invoices")
def list_invoices(staff: FinanceStaff, db: DbSession, p: Annotated[Page, Depends(page)],
                  status: InvoiceStatus | None = None):
    """e-Arşiv entegratörü (Paraşüt/Logo/Uyumsoft) seçilince kesim otomatik olacak."""
    q = select(Invoice)
    if status:
        q = q.where(Invoice.status == status)
    rows = list(db.scalars(q.order_by(Invoice.created_at.desc()).limit(p.limit).offset(p.offset)))
    bookings_by_id = {b.id: b for b in db.scalars(
        select(Booking).where(Booking.id.in_({i.booking_id for i in rows}))).unique()}

    def amount(i: Invoice) -> dict:
        """K-95: Standart pakette şirket yalnızca kaporayı (kendi payını) faturalar; nakit şoförün gelirdir."""
        b = bookings_by_id[i.booking_id]
        charge = next((c for c in b.charges if c.id == i.charge_id), None) if i.charge_id else None
        # K-96: otel rezervasyonunda fatura misafire değil otele kesilir.
        billed_to = {"name": b.partner.billing_title or b.partner.name, "tax_office": b.partner.tax_office,
                     "tax_number": b.partner.tax_number, "address": b.partner.billing_address} if b.partner else None
        return {"booking_code": b.booking_code, "currency": b.currency.value, "billed_to": billed_to,
                "amount": f"{(charge.amount if charge else packages.payable(b)):.2f}"}

    return [{**amount(i), "id": str(i.id), "booking_id": str(i.booking_id),
             "charge_id": str(i.charge_id) if i.charge_id else None, "type": i.type, "gib_ref": i.gib_ref,
             "status": i.status.value, "issued_at": i.issued_at, "created_at": i.created_at} for i in rows]
