"""K-94 U-ETDS: yolcu kimlikleri, bildirim kaydı, atanmamış iş alarmı, sürücü TC kimlik no

- booking_passengers: rezervasyondaki yolcuların kimliği (ad, soyad, kimlik no şifreli; `purge_at` ile süreli silme).
- uetds_submissions: bacak başına U-ETDS bildirim durumu.
- booking_legs.unassigned_alarm_at: atanmamış iş alarmının gönderildiği an.
- drivers.national_id: sürücünün TC kimlik numarası (şifreli; U-ETDS bildirimi ister).

Yeni tablolar uygulama rolüne varsayılan yetkilerle açılır (db_roles.ensure_app_role, ALTER DEFAULT PRIVILEGES).

Revision ID: 0029
Revises: 0028
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: Union[str, None] = "0028"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "booking_passengers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("booking_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("first_name", sa.Text(), nullable=False),
        sa.Column("last_name", sa.Text(), nullable=False),
        sa.Column("nationality", sa.String(2), nullable=False),
        sa.Column("gender", sa.String(1), nullable=False),
        sa.Column("id_number", sa.Text(), nullable=False),
        sa.Column("purge_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["booking_id"], ["bookings.id"], ondelete="CASCADE",
                                name=op.f("fk_booking_passengers_booking_id_bookings")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_booking_passengers")),
        sa.UniqueConstraint("booking_id", "position", name=op.f("uq_booking_passengers_booking_id")),
    )
    op.create_index(op.f("ix_booking_passengers_purge_at"), "booking_passengers", ["purge_at"])

    op.create_table(
        "uetds_submissions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("booking_leg_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("trip_ref", sa.String(64), nullable=True),
        sa.Column("driver_id", sa.Uuid(), nullable=True),
        sa.Column("vehicle_id", sa.Uuid(), nullable=True),
        sa.Column("attempts", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("last_error", sa.String(300), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('gonderildi', 'hata', 'iptal')",
                           name=op.f("ck_uetds_submissions_status_values")),
        sa.ForeignKeyConstraint(["booking_leg_id"], ["booking_legs.id"], ondelete="CASCADE",
                                name=op.f("fk_uetds_submissions_booking_leg_id_booking_legs")),
        sa.ForeignKeyConstraint(["driver_id"], ["drivers.id"], name=op.f("fk_uetds_submissions_driver_id_drivers")),
        sa.ForeignKeyConstraint(["vehicle_id"], ["vehicles.id"],
                                name=op.f("fk_uetds_submissions_vehicle_id_vehicles")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_uetds_submissions")),
        sa.UniqueConstraint("booking_leg_id", name=op.f("uq_uetds_submissions_booking_leg_id")),
    )
    op.create_index(op.f("ix_uetds_submissions_next_attempt_at"), "uetds_submissions", ["next_attempt_at"])

    op.add_column("booking_legs", sa.Column("unassigned_alarm_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("drivers", sa.Column("national_id", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("drivers", "national_id")
    op.drop_column("booking_legs", "unassigned_alarm_at")
    op.drop_index(op.f("ix_uetds_submissions_next_attempt_at"), table_name="uetds_submissions")
    op.drop_table("uetds_submissions")
    op.drop_index(op.f("ix_booking_passengers_purge_at"), table_name="booking_passengers")
    op.drop_table("booking_passengers")
