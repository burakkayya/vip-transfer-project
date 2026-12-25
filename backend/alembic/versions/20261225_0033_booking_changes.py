"""K-103: ek ödemeler (günlük aşım, değişiklik farkı) ve faturanın ek ödemeye bağlanması.

Revision ID: 0033
Revises: 0032
"""

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "booking_charges",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("booking_id", sa.Uuid(), nullable=False),
        sa.Column("booking_leg_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("extra_hours", sa.Integer(), nullable=True),
        sa.Column("extra_km", sa.Integer(), nullable=True),
        sa.Column("note", sa.String(500), nullable=True),
        sa.Column("payment_id", sa.Uuid(), nullable=True),
        sa.Column("ledger_id", sa.Uuid(), nullable=True),
        sa.Column("approved_by", sa.Uuid(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("kind IN ('daily_overage', 'change_difference')", name=op.f("ck_booking_charges_kind_values")),
        sa.CheckConstraint("status IN ('onay_bekliyor', 'odeme_bekliyor', 'odendi', 'iptal', 'iade')",
                           name=op.f("ck_booking_charges_status_values")),
        sa.CheckConstraint("amount > 0", name=op.f("ck_booking_charges_positive_amount")),
        sa.ForeignKeyConstraint(["booking_id"], ["bookings.id"], name=op.f("fk_booking_charges_booking_id_bookings"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["booking_leg_id"], ["booking_legs.id"],
                                name=op.f("fk_booking_charges_booking_leg_id_booking_legs"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["payment_id"], ["payments.id"], name=op.f("fk_booking_charges_payment_id_payments")),
        sa.ForeignKeyConstraint(["ledger_id"], ["driver_ledger.id"],
                                name=op.f("fk_booking_charges_ledger_id_driver_ledger")),
        sa.ForeignKeyConstraint(["approved_by"], ["users.id"], name=op.f("fk_booking_charges_approved_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_booking_charges")),
    )
    op.create_index(op.f("ix_booking_charges_booking_id"), "booking_charges", ["booking_id"])
    op.create_index(op.f("ix_booking_charges_booking_leg_id"), "booking_charges", ["booking_leg_id"])
    op.create_index(op.f("ix_booking_charges_payment_id"), "booking_charges", ["payment_id"])
    op.create_index("uq_booking_charges_one_overage", "booking_charges", ["booking_leg_id"], unique=True,
                    postgresql_where=sa.text("kind = 'daily_overage'"))
    op.create_table(
        "booking_charge_shares",
        sa.Column("charge_id", sa.Uuid(), nullable=False),
        sa.Column("booking_leg_id", sa.Uuid(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("ledger_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(["charge_id"], ["booking_charges.id"], ondelete="CASCADE",
                                name=op.f("fk_booking_charge_shares_charge_id_booking_charges")),
        sa.ForeignKeyConstraint(["booking_leg_id"], ["booking_legs.id"], ondelete="CASCADE",
                                name=op.f("fk_booking_charge_shares_booking_leg_id_booking_legs")),
        sa.ForeignKeyConstraint(["ledger_id"], ["driver_ledger.id"],
                                name=op.f("fk_booking_charge_shares_ledger_id_driver_ledger")),
        sa.PrimaryKeyConstraint("charge_id", "booking_leg_id", name=op.f("pk_booking_charge_shares")),
    )
    op.create_index(op.f("ix_booking_charge_shares_booking_leg_id"), "booking_charge_shares", ["booking_leg_id"])
    op.add_column("invoices", sa.Column("charge_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(op.f("fk_invoices_charge_id_booking_charges"), "invoices", "booking_charges",
                          ["charge_id"], ["id"])


def downgrade() -> None:
    op.drop_constraint(op.f("fk_invoices_charge_id_booking_charges"), "invoices", type_="foreignkey")
    op.drop_column("invoices", "charge_id")
    op.drop_table("booking_charge_shares")
    op.drop_table("booking_charges")
