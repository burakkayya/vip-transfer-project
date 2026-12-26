"""K-99: boş dönüş. Şoförün kaynak iş için verdiği onay, eşleşen işin kaynağı ve hakediş oranı.

Revision ID: 0036
Revises: 0035
"""

import sqlalchemy as sa
from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "empty_leg_optins",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("booking_leg_id", sa.Uuid(), nullable=False),
        sa.Column("driver_id", sa.Uuid(), nullable=False),
        sa.Column("home_region_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["booking_leg_id"], ["booking_legs.id"], ondelete="CASCADE",
                                name=op.f("fk_empty_leg_optins_booking_leg_id_booking_legs")),
        sa.ForeignKeyConstraint(["driver_id"], ["drivers.id"], name=op.f("fk_empty_leg_optins_driver_id_drivers")),
        sa.ForeignKeyConstraint(["home_region_id"], ["regions.id"],
                                name=op.f("fk_empty_leg_optins_home_region_id_regions")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_empty_leg_optins")),
        sa.UniqueConstraint("booking_leg_id", "driver_id", name=op.f("uq_empty_leg_optins_booking_leg_id_driver_id")),
    )
    op.create_index("ix_empty_leg_optins_open", "empty_leg_optins", ["driver_id"],
                    postgresql_where=sa.text("withdrawn_at IS NULL"))
    op.add_column("booking_legs", sa.Column("empty_leg_source_leg_id", sa.Uuid(), nullable=True))
    op.add_column("booking_legs", sa.Column("empty_leg_rate", sa.Numeric(4, 3), nullable=True))
    op.create_foreign_key(op.f("fk_booking_legs_empty_leg_source_leg_id_booking_legs"), "booking_legs", "booking_legs",
                          ["empty_leg_source_leg_id"], ["id"], ondelete="SET NULL")
    op.create_index(op.f("ix_booking_legs_empty_leg_source_leg_id"), "booking_legs", ["empty_leg_source_leg_id"])
    op.add_column("drivers", sa.Column("home_region_id", sa.Integer(), nullable=True))
    op.create_foreign_key(op.f("fk_drivers_home_region_id_regions"), "drivers", "regions", ["home_region_id"], ["id"])


def downgrade() -> None:
    op.drop_constraint(op.f("fk_drivers_home_region_id_regions"), "drivers", type_="foreignkey")
    op.drop_column("drivers", "home_region_id")
    op.drop_index(op.f("ix_booking_legs_empty_leg_source_leg_id"), table_name="booking_legs")
    op.drop_constraint(op.f("fk_booking_legs_empty_leg_source_leg_id_booking_legs"), "booking_legs", type_="foreignkey")
    op.drop_column("booking_legs", "empty_leg_rate")
    op.drop_column("booking_legs", "empty_leg_source_leg_id")
    op.drop_table("empty_leg_optins")
