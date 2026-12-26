from fastapi import APIRouter

from app.api.admin import (
    catalog,
    changes,
    finance,
    fleet,
    incidents,
    manual_bookings,
    meeting_guides,
    operations,
    partners,
    people,
    popular_places,
    trip_review,
)

router = APIRouter(prefix="/admin")
for module in (operations, changes, manual_bookings, meeting_guides, partners, trip_review, fleet, catalog, popular_places, finance, people,
               incidents):
    router.include_router(module.router)
