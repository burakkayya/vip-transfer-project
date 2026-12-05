"""Tüm modeller burada içe aktarılır ki Alembic metadata'yı eksiksiz görsün."""

from app.models.base import Base
from app.models.booking import (
    Booking,
    BookingLeg,
    DispatchOffer,
    FlightInfo,
    MeetingGuide,
    TripEvent,
    TripMessage,
    TripRating,
    TripUpdate,
)
from app.models.contact import CallSession, OutboundMessage
from app.models.customer import Consent, Customer, DataRequest
from app.models.finance import (
    DriverLedger,
    DriverPayout,
    DriverReceivable,
    Invoice,
    Payment,
    PaymentWebhook,
    Refund,
)
from app.models.fleet import (
    Document,
    DocumentReview,
    Driver,
    DriverVehicleAssignment,
    Vehicle,
    VehicleType,
)
from app.models.identity import AuthSession, OtpChallenge, Role, User, user_roles
from app.models.observability import BookingActivity, Incident, IncidentOccurrence
from app.models.ops import AuditLog, Notification, NotificationTemplate, SystemSetting
from app.models.pricing import (
    CancellationPolicy,
    CancellationPolicyTier,
    CommissionRule,
    ExchangeRate,
    PopularPlace,
    DailyRate,
    PricingRule,
    Region,
    RoundTripDiscount,
)

__all__ = [
    "AuditLog",
    "AuthSession",
    "Base",
    "Booking",
    "CallSession",
    "BookingActivity",
    "BookingLeg",
    "CancellationPolicy",
    "CancellationPolicyTier",
    "CommissionRule",
    "Consent",
    "Customer",
    "DataRequest",
    "DispatchOffer",
    "Document",
    "DocumentReview",
    "Driver",
    "DriverLedger",
    "DriverReceivable",
    "DriverPayout",
    "DriverVehicleAssignment",
    "Incident",
    "IncidentOccurrence",
    "ExchangeRate",
    "FlightInfo",
    "Invoice",
    "MeetingGuide",
    "Notification",
    "OutboundMessage",
    "NotificationTemplate",
    "OtpChallenge",
    "Payment",
    "PaymentWebhook",
    "PopularPlace",
    "DailyRate",
    "PricingRule",
    "Refund",
    "Region",
    "Role",
    "RoundTripDiscount",
    "SystemSetting",
    "TripEvent",
    "TripMessage",
    "TripRating",
    "TripUpdate",
    "User",
    "Vehicle",
    "VehicleType",
    "user_roles",
]
