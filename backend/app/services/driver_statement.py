"""Sürücü hakediş dökümü (K-89): web panelindeki döküm sayfası ve Excel aynı veriden üretilir.

Dönem İstanbul saatine göre gün aralığıdır (her iki uç dahil). Hakediş satırı oluşturulma anına, ödeme ödeme
anına (yoksa oluşturulma), şirkete borç (nakit iş) oluşturulma anına göre döneme girer.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app import xlsx
from app.errors import DomainError
from app.localtime import LOCAL_TZ
from app.models import BookingLeg, Driver, DriverLedger, DriverPayout, DriverReceivable
from app.models.enums import LedgerStatus

MAX_DAYS = 366
KIND_LABEL = {"trip": "Yolculuk", "tip": "Bahşiş", "no_show": "Yolcu gelmedi", "relay": "Yarım kalan yolculuk payı", "extra": "Ek ödeme"}
LEDGER_STATUS_LABEL = {"beklemede": "Ödeme bekliyor", "odendi": "Ödendi", "iptal": "İptal"}
PAYOUT_STATUS_LABEL = {"beklemede": "Hazırlanıyor", "odendi": "Ödendi", "basarisiz": "Başarısız"}
RECEIVABLE_STATUS_LABEL = {"acik": "Açık", "kapandi": "Ödendi", "iptal": "İptal"}


def period(date_from: date | None, date_to: date | None, today: date) -> tuple[date, date]:
    """Varsayılan: bu ayın başından bugüne. Aralık ters ya da 366 günden uzunsa 400 `invalid_range`."""
    start = date_from or today.replace(day=1)
    end = date_to or today
    if end < start or (end - start).days >= MAX_DAYS:
        raise DomainError(f"tarih aralığı en çok {MAX_DAYS} gün olabilir", code="invalid_range")
    return start, end


def _bounds(start: date, end: date) -> tuple[datetime, datetime]:
    return (datetime.combine(start, time.min, LOCAL_TZ),
            datetime.combine(end + timedelta(days=1), time.min, LOCAL_TZ))


def _local(dt: datetime | None) -> str | None:
    return dt.astimezone(LOCAL_TZ).isoformat() if dt is not None else None


def _money(v: Decimal | None) -> str | None:
    return f"{v:.2f}" if v is not None else None


def build(db: Session, driver: Driver, start: date, end: date) -> dict:
    lo, hi = _bounds(start, end)
    ledger = list(db.scalars(
        select(DriverLedger)
        .where(DriverLedger.driver_id == driver.id, DriverLedger.created_at >= lo, DriverLedger.created_at < hi)
        .order_by(DriverLedger.created_at)
    ))
    leg_ids = {r.booking_leg_id for r in ledger}
    receivables = list(db.scalars(
        select(DriverReceivable)
        .where(DriverReceivable.driver_id == driver.id, DriverReceivable.created_at >= lo,
               DriverReceivable.created_at < hi)
        .order_by(DriverReceivable.created_at)
    ))
    leg_ids |= {r.booking_leg_id for r in receivables}
    legs = {leg.id: leg for leg in db.scalars(
        select(BookingLeg).options(joinedload(BookingLeg.booking)).where(BookingLeg.id.in_(leg_ids))
    ).unique()} if leg_ids else {}

    payout_ids = {r.payout_id for r in ledger if r.payout_id}
    paid_on = func.coalesce(DriverPayout.paid_at, DriverPayout.created_at)
    payouts = list(db.scalars(
        select(DriverPayout)
        .where(DriverPayout.driver_id == driver.id, paid_on >= lo, paid_on < hi)
        .order_by(paid_on)
    ))
    payout_by_id = {p.id: p for p in payouts}
    missing = payout_ids - payout_by_id.keys()
    if missing:  # döneme giren işin ödemesi dönem dışında yapılmış olabilir; ödeme tarihi yine gösterilir
        payout_by_id |= {p.id: p for p in db.scalars(select(DriverPayout).where(DriverPayout.id.in_(missing)))}
    counts = dict(db.execute(
        select(DriverLedger.payout_id, func.count()).where(DriverLedger.payout_id.in_([p.id for p in payouts]))
        .group_by(DriverLedger.payout_id)
    ).all()) if payouts else {}

    def leg_info(leg_id):
        leg = legs.get(leg_id)
        if leg is None:
            return None, None, None
        return leg.booking.booking_code, _local(leg.pickup_at), f"{leg.pickup_region.name} → {leg.dropoff_region.name}"

    entries = []
    totals_try: dict[str, Decimal] = defaultdict(Decimal)
    by_currency: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for r in ledger:
        code, pickup_at, route = leg_info(r.booking_leg_id)
        payout = payout_by_id.get(r.payout_id) if r.payout_id else None
        entries.append({
            "id": str(r.id), "created_at": _local(r.created_at), "booking_code": code, "pickup_at": pickup_at,
            "route": route, "kind": r.kind, "gross": _money(r.gross_amount), "commission": _money(r.commission_amount),
            "net": _money(r.net_amount), "currency": r.currency.value, "net_try": _money(r.net_amount_try),
            "status": r.status.value, "paid_at": _local(payout.paid_at) if payout else None,
        })
        if r.status is not LedgerStatus.CANCELLED:
            totals_try[r.status.value] += r.net_amount_try or Decimal(0)
            c = by_currency[r.currency.value]
            c["gross"] += r.gross_amount
            c["commission"] += r.commission_amount
            c["net"] += r.net_amount

    owed: dict[str, Decimal] = defaultdict(Decimal)
    receivable_rows = []
    for r in receivables:
        code, pickup_at, route = leg_info(r.booking_leg_id)
        receivable_rows.append({
            "id": str(r.id), "created_at": _local(r.created_at), "booking_code": code, "route": route,
            "collected": _money(r.collected_amount), "amount": _money(r.amount), "currency": r.currency.value,
            "status": r.status.value, "reference": r.reference, "closed_at": _local(r.closed_at),
        })
        if r.status.value == "acik":
            owed[r.currency.value] += r.amount

    return {
        "driver_name": driver.full_name,
        "iban_last4": driver.iban[-4:] if driver.iban else None,
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "entries": entries,
        "payouts": [{"id": str(p.id), "created_at": _local(p.created_at), "paid_at": _local(p.paid_at),
                     "total_try": _money(p.total_try), "status": p.status.value, "reference": p.provider_ref,
                     "entry_count": counts.get(p.id, 0)} for p in payouts],
        "receivables": receivable_rows,
        "totals": {
            "pending_try": _money(totals_try["beklemede"]),
            "paid_try": _money(totals_try["odendi"]),
            "net_try": _money(totals_try["beklemede"] + totals_try["odendi"]),
            "paid_out_try": _money(sum((p.total_try for p in payouts if p.status.value == "odendi"), Decimal(0))),
            "by_currency": {cur: {k: _money(v) for k, v in vals.items()} for cur, vals in by_currency.items()},
            "owed": {cur: _money(v) for cur, v in owed.items()},
            "count": sum(1 for r in ledger if r.status is not LedgerStatus.CANCELLED),
            # TL karşılığı henüz olmayan (kur bekleyen) satırlar TL toplamlarına girmez; sayısı ayrıca verilir.
            "pending_rate_count": sum(1 for r in ledger
                                      if r.status is not LedgerStatus.CANCELLED and r.net_amount_try is None),
        },
    }


def _num(v: str | None) -> Decimal | None:
    return Decimal(v) if v is not None else None


def _dt(v: str | None) -> str:
    return datetime.fromisoformat(v).strftime("%d.%m.%Y %H:%M") if v else ""


def to_xlsx(data: dict) -> bytes:
    t = data["totals"]
    d1 = date.fromisoformat(data["date_from"]).strftime("%d.%m.%Y")
    d2 = date.fromisoformat(data["date_to"]).strftime("%d.%m.%Y")
    summary = [
        ["Getaway Transfers — Sürücü hakediş dökümü"],
        ["Sürücü", data["driver_name"]],
        ["Dönem", f"{d1} – {d2}"],
        ["IBAN", f"…{data['iban_last4']}" if data["iban_last4"] else "—"],
        [],
        ["Toplam iş", t["count"]],
        ["Net hakediş (TL)", _num(t["net_try"])],
        ["Ödeme bekleyen (TL)", _num(t["pending_try"])],
        ["Ödenen hakediş (TL)", _num(t["paid_try"])],
        ["Dönemde yapılan ödemeler (TL)", _num(t["paid_out_try"])],
    ]
    if t["pending_rate_count"]:
        summary.append([f"Not: {t['pending_rate_count']} işin TL karşılığı kur bekliyor; TL toplamlarına dahil değil."])
    for cur, vals in sorted(t["by_currency"].items()):
        summary.append([f"Brüt / komisyon / net ({cur})", _num(vals["gross"]), _num(vals["commission"]), _num(vals["net"])])
    for cur, amount in sorted(t["owed"].items()):
        summary.append([f"Şirkete açık borç, nakit işler ({cur})", _num(amount)])

    entries = [["Tarih", "Rezervasyon", "Alış zamanı", "Güzergâh", "Tür", "Brüt", "Komisyon", "Net", "Para birimi",
                "Net (TL)", "Durum", "Ödeme tarihi"]]
    for e in data["entries"]:
        entries.append([_dt(e["created_at"]), e["booking_code"], _dt(e["pickup_at"]), e["route"],
                        KIND_LABEL.get(e["kind"].rstrip("0123456789"), e["kind"]), _num(e["gross"]), _num(e["commission"]), _num(e["net"]),
                        e["currency"], _num(e["net_try"]), LEDGER_STATUS_LABEL.get(e["status"], e["status"]),
                        _dt(e["paid_at"])])
    payouts = [["Ödeme tarihi", "Tutar (TL)", "İş sayısı", "Durum", "Dekont / referans"]]
    for p in data["payouts"]:
        payouts.append([_dt(p["paid_at"] or p["created_at"]), _num(p["total_try"]), p["entry_count"],
                        PAYOUT_STATUS_LABEL.get(p["status"], p["status"]), p["reference"]])
    owed = [["Tarih", "Rezervasyon", "Güzergâh", "Tahsil edilen", "Şirket payı", "Para birimi", "Durum", "Dekont"]]
    for r in data["receivables"]:
        owed.append([_dt(r["created_at"]), r["booking_code"], r["route"], _num(r["collected"]), _num(r["amount"]),
                     r["currency"], RECEIVABLE_STATUS_LABEL.get(r["status"], r["status"]), r["reference"]])
    return xlsx.write([
        xlsx.Sheet("Özet", summary, widths=[38, 18, 14, 14], header_rows=1),
        xlsx.Sheet("Hakedişler", entries, widths=[17, 14, 17, 36, 14, 10, 10, 10, 11, 12, 15, 17]),
        xlsx.Sheet("Ödemeler", payouts, widths=[17, 12, 10, 13, 24]),
        xlsx.Sheet("Nakit işler", owed, widths=[17, 14, 36, 13, 12, 11, 10, 24]),
    ])
