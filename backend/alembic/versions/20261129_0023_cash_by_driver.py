"""Sürücüye nakit ödeme (manuel rezervasyon) ve sürücüden alınacaklar

- `bookings.cash_by_driver`: yolcu yolculukta sürücüye nakit öder.
- `driver_receivables`: nakit işte şirket payı; sürücü şirkete öder, finans dekontla kapatır
  (hakedişten düşülmez, 2026-11-29 kullanıcı kararı).

Revision ID: 0023
Revises: 0022
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: Union[str, None] = "0022"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("bookings", sa.Column("cash_by_driver", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "driver_receivables",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("driver_id", sa.Uuid(), sa.ForeignKey("drivers.id"), nullable=False, index=True),
        sa.Column("booking_leg_id", sa.Uuid(), sa.ForeignKey("booking_legs.id"), nullable=False),
        sa.Column("collected_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="acik"),
        sa.Column("reference", sa.String(length=100)),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("closed_by_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("booking_leg_id", name="uq_driver_receivable_leg"),
    )


def downgrade() -> None:
    op.drop_table("driver_receivables")
    op.drop_column("bookings", "cash_by_driver")
