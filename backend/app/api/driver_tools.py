"""Sürücü araçları uçları (K-63): "yolcu gelmedi", çıkış önerisi, günlük plan."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.api.deps import CurrentDriver, DbSession, Now
from app.api.driver import TripOut, _own_trip_out, _trip_out
from app.api.schemas import MoneyStr
from app.api.trips import JobOut, _job_out
from app.errors import NotFound
from app.localtime import local_date
from app.models import BookingLeg, Driver
from app.models.enums import LegStatus
from app.providers.routing import Point
from app.services import driver_tools, empty_legs, live_location, system_settings

router = APIRouter(prefix="/driver", tags=["driver"])


def _own_leg(db, driver, leg_id: uuid.UUID, *, lock: bool = False) -> BookingLeg:
    leg = db.get(BookingLeg, leg_id, with_for_update={"of": BookingLeg} if lock else None)
    if leg is None or leg.driver_id != driver.id:
        raise NotFound("yolculuk bulunamadı")
    return leg


class PointIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


@router.post("/trips/{leg_id}/no-show", response_model=TripOut)
def no_show(leg_id: uuid.UUID, body: PointIn, driver: CurrentDriver, db: DbSession, now: Now):
    """Ücretsiz bekleme dolduysa ve sürücü alış noktasındaysa yolcu gelmedi kaydı (konum ve zamanla)."""
    leg = _own_leg(db, driver, leg_id, lock=True)
    driver_tools.mark_no_show(db, driver, leg, Point(Decimal(str(body.lat)), Decimal(str(body.lng))), now)
    db.commit()
    live_location.clear(leg)
    return _trip_out(leg, with_route=True)


class DepartureOut(BaseModel):
    target_at: datetime
    drive_minutes: int
    leave_at: datetime
    based_on_flight: bool


@router.get("/trips/{leg_id}/departure", response_model=DepartureOut)
def departure(leg_id: uuid.UUID, driver: CurrentDriver, db: DbSession,
              lat: float = Query(ge=-90, le=90), lng: float = Query(ge=-180, le=180)):
    leg = _own_leg(db, driver, leg_id)
    d = driver_tools.departure(leg, Point(Decimal(str(lat)), Decimal(str(lng))))
    return DepartureOut(**d.__dict__)


class PlanOut(BaseModel):
    day: date
    trips: list[TripOut]
    earnings: dict[str, MoneyStr]
    earnings_try: MoneyStr | None
    return_jobs: list[JobOut]


# --- K-99 boş dönüş --------------------------------------------------------------


class EmptyLegOut(BaseModel):
    available: bool
    opted_in: bool
    share_percent: int
    home_region_id: int
    home_region: str
    # Onaydan sonra atanan iş.
    matched_leg_id: uuid.UUID | None = None


class EmptyLegIn(BaseModel):
    home_region_id: int


def _own_trip(db, driver: Driver, leg_id: uuid.UUID) -> BookingLeg:
    leg = db.get(BookingLeg, leg_id)
    if leg is None or leg.driver_id != driver.id:
        raise NotFound("yolculuk bulunamadı")
    return leg


def _empty_leg_out(db, driver: Driver, leg: BookingLeg) -> EmptyLegOut:
    optin = empty_legs.optin_for(db, leg.id, driver.id)
    home = empty_legs.home_of(db, leg, driver, optin)
    match = empty_legs.matched_leg(db, leg, driver.id)
    return EmptyLegOut(
        available=empty_legs.available(db, leg, driver, home),
        opted_in=optin is not None and optin.withdrawn_at is None,
        share_percent=system_settings.get(db, "empty_leg_share_percent"),
        home_region_id=home.id, home_region=home.name, matched_leg_id=match.id if match else None)


@router.get("/trips/{leg_id}/empty-leg", response_model=EmptyLegOut)
def empty_leg(leg_id: uuid.UUID, driver: CurrentDriver, db: DbSession):
    return _empty_leg_out(db, driver, _own_trip(db, driver, leg_id))


@router.post("/trips/{leg_id}/empty-leg", response_model=EmptyLegOut)
def empty_leg_opt_in(leg_id: uuid.UUID, body: EmptyLegIn, driver: CurrentDriver, db: DbSession, now: Now):
    leg = _own_trip(db, driver, leg_id)
    empty_legs.opt_in(db, driver, leg, body.home_region_id, now)
    db.commit()
    return _empty_leg_out(db, driver, leg)


@router.delete("/trips/{leg_id}/empty-leg", response_model=EmptyLegOut)
def empty_leg_withdraw(leg_id: uuid.UUID, driver: CurrentDriver, db: DbSession):
    leg = _own_trip(db, driver, leg_id)
    empty_legs.withdraw(db, driver, leg)
    db.commit()
    return _empty_leg_out(db, driver, leg)


@router.get("/plan", response_model=PlanOut)
def plan(driver: CurrentDriver, db: DbSession, now: Now, day: date | None = None):
    """Seçilen günün planı (varsayılan yarın): işler, tahmini kazanç, dönüş işi önerileri."""
    today = local_date(now)
    day = day or today + timedelta(days=1)
    if not today - timedelta(days=1) <= day <= today + timedelta(days=14):
        day = today + timedelta(days=1)
    legs = driver_tools.day_legs(db, driver, day)
    by_currency, total_try = driver_tools.earnings(db, legs, now)
    upcoming = [leg for leg in legs if leg.status is not LegStatus.COMPLETED]
    suggestions = driver_tools.return_suggestions(db, driver, upcoming, now)
    return PlanOut(
        day=day,
        trips=[_own_trip_out(leg, now) for leg in legs],
        earnings=by_currency,
        earnings_try=total_try,
        return_jobs=[_job_out(db, job, driver, at=None, detail=False, now=now) for job in suggestions],
    )
