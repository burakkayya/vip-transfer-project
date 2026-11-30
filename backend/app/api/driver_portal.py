"""Sürücü web paneli uçları (K-89): hakediş dökümü ve Excel indirme. Mobil uygulama da kullanabilir."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Query, Response

from app.api.deps import ClientIp, CurrentDriver, DbSession, Now
from app.localtime import local_date
from app.services import audit, driver_statement

router = APIRouter(prefix="/driver", tags=["driver"])


@router.get("/statement")
def statement(driver: CurrentDriver, db: DbSession, now: Now,
              date_from: date | None = Query(default=None), date_to: date | None = Query(default=None)):
    start, end = driver_statement.period(date_from, date_to, local_date(now))
    return driver_statement.build(db, driver, start, end)


@router.get("/statement.xlsx")
def statement_xlsx(driver: CurrentDriver, db: DbSession, now: Now, ip: ClientIp,
                   date_from: date | None = Query(default=None), date_to: date | None = Query(default=None)):
    start, end = driver_statement.period(date_from, date_to, local_date(now))
    data = driver_statement.to_xlsx(driver_statement.build(db, driver, start, end))
    audit.record(db, actor_id=driver.user_id, action="driver.statement_export", entity_type="driver",
                 entity_id=driver.id, ip=ip, changes={"date_from": start.isoformat(), "date_to": end.isoformat()})
    db.commit()
    name = f"getaway-hakedis-{start.isoformat()}_{end.isoformat()}.xlsx"
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"},
    )
