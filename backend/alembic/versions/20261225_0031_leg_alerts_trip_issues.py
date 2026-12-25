"""K-101 şoför ve operasyon uyarıları

- leg_alerts: bacak başına bir kez verilen uyarıların kaydı (gecikme, bitirilmeyen yolculuk, yeni iş, çakışma).
- trip_issues: şoförün bildirdiği sorun (arıza, kaza, gecikme), iş bırakma isteği ve fazla yolcu bildirimi.
- booking_legs.relay_*: yolcu araçtayken şoför değiştiyse yeni şoförün yolcuyu alacağı nokta.
- documents.expiry_warned_days: süresi yaklaşan belge için verilen son uyarının eşiği (30, 7).
- trip_updates.booking_leg_id boş olabilir (belge uyarısı bir yolculuğa bağlı değildir).

Revision ID: 0031
Revises: 0030
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: Union[str, None] = "0030"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "leg_alerts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("booking_leg_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["booking_leg_id"], ["booking_legs.id"], ondelete="CASCADE",
                                name=op.f("fk_leg_alerts_booking_leg_id_booking_legs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_leg_alerts")),
        sa.UniqueConstraint("booking_leg_id", "code", name=op.f("uq_leg_alerts_booking_leg_id")),
    )
    op.create_table(
        "trip_issues",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("booking_leg_id", sa.Uuid(), nullable=False),
        sa.Column("driver_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(20), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("passenger_count", sa.SmallInteger(), nullable=True),
        sa.Column("latitude", sa.Numeric(9, 6), nullable=True),
        sa.Column("longitude", sa.Numeric(9, 6), nullable=True),
        sa.Column("status", sa.String(10), server_default="open", nullable=False),
        sa.Column("resolution", sa.String(20), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("resolved_by", sa.Uuid(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('open', 'resolved')", name=op.f("ck_trip_issues_status_values")),
        sa.CheckConstraint("kind IN ('breakdown', 'accident', 'delay', 'other', 'release_request', "
                           "'extra_passengers')", name=op.f("ck_trip_issues_kind_values")),
        sa.ForeignKeyConstraint(["booking_leg_id"], ["booking_legs.id"], ondelete="CASCADE",
                                name=op.f("fk_trip_issues_booking_leg_id_booking_legs")),
        sa.ForeignKeyConstraint(["driver_id"], ["drivers.id"], name=op.f("fk_trip_issues_driver_id_drivers")),
        sa.ForeignKeyConstraint(["resolved_by"], ["users.id"], name=op.f("fk_trip_issues_resolved_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_trip_issues")),
    )
    op.create_index(op.f("ix_trip_issues_booking_leg_id"), "trip_issues", ["booking_leg_id"])
    # Aynı işte aynı türden tek açık bildirim (çift basış ve yarış).
    op.create_index("uq_trip_issues_one_open", "trip_issues", ["booking_leg_id", "kind"], unique=True,
                    postgresql_where=sa.text("status = 'open'"))

    op.add_column("booking_legs", sa.Column("relay_lat", sa.Numeric(9, 6), nullable=True))
    op.add_column("booking_legs", sa.Column("relay_lng", sa.Numeric(9, 6), nullable=True))
    op.add_column("booking_legs", sa.Column("relay_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("booking_legs", sa.Column("relay_share", sa.Numeric(12, 2), nullable=True))
    op.add_column("documents", sa.Column("expiry_warned_days", sa.SmallInteger(), nullable=True))
    op.alter_column("trip_updates", "booking_leg_id", existing_type=sa.Uuid(), nullable=True)


def downgrade() -> None:
    op.execute("DELETE FROM trip_updates WHERE booking_leg_id IS NULL")
    op.alter_column("trip_updates", "booking_leg_id", existing_type=sa.Uuid(), nullable=False)
    op.drop_column("documents", "expiry_warned_days")
    op.drop_column("booking_legs", "relay_share")
    op.drop_column("booking_legs", "relay_at")
    op.drop_column("booking_legs", "relay_lng")
    op.drop_column("booking_legs", "relay_lat")
    op.drop_index("uq_trip_issues_one_open", table_name="trip_issues")
    op.drop_index(op.f("ix_trip_issues_booking_leg_id"), table_name="trip_issues")
    op.drop_table("trip_issues")
    op.drop_table("leg_alerts")
