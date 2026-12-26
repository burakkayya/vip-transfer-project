"""K-95, K-98, K-104: Standart ve Plus paketi, kuponlar, personel iptalinin kaynağı, genel komisyon %25.

Var olan veritabanında açık genel komisyon kuralı kapatılır ve %25 yeni sürüm eklenir (0014 ile aynı kural: eski
rezervasyon kendi dondurulmuş oranıyla kalır, ileri tarihli genel kurala dokunulmaz). Plus iptal politikası
(24 saate kadar tam iade) da yalnızca var olan veritabanına eklenir; boş veritabanında ikisini de seed yazar.

Revision ID: 0034
Revises: 0033
"""

import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(12, 2)


def upgrade() -> None:
    op.create_table(
        "coupons",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(12), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("percent", sa.SmallInteger(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("source_booking_id", sa.Uuid(), nullable=True),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_booking_id", sa.Uuid(), nullable=True),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("kind IN ('return', 'apology')", name=op.f("ck_coupons_kind_values")),
        sa.CheckConstraint("percent BETWEEN 1 AND 50", name=op.f("ck_coupons_percent_range")),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], name=op.f("fk_coupons_customer_id_customers"),
                                ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_booking_id"], ["bookings.id"],
                                name=op.f("fk_coupons_source_booking_id_bookings"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["used_booking_id"], ["bookings.id"],
                                name=op.f("fk_coupons_used_booking_id_bookings"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coupons")),
        sa.UniqueConstraint("code", name=op.f("uq_coupons_code")),
    )
    op.create_index(op.f("ix_coupons_customer_id"), "coupons", ["customer_id"])
    op.create_index(op.f("ix_coupons_source_booking_id"), "coupons", ["source_booking_id"])
    op.create_index(op.f("ix_coupons_used_booking_id"), "coupons", ["used_booking_id"])
    op.create_index("uq_coupons_one_return", "coupons", ["source_booking_id"], unique=True,
                    postgresql_where=sa.text("kind = 'return'"))

    op.add_column("bookings", sa.Column("payment_plan", sa.String(10), server_default="full", nullable=False))
    op.add_column("bookings", sa.Column("plan_fee", MONEY, server_default="0", nullable=False))
    op.add_column("bookings", sa.Column("discount_amount", MONEY, server_default="0", nullable=False))
    op.add_column("bookings", sa.Column("card_amount", MONEY, nullable=True))
    op.add_column("bookings", sa.Column("cash_amount", MONEY, server_default="0", nullable=False))
    op.add_column("bookings", sa.Column("coupon_id", sa.Uuid(), nullable=True))
    op.add_column("bookings", sa.Column("cancel_source", sa.String(10), nullable=True))
    op.create_foreign_key(op.f("fk_bookings_coupon_id_coupons"), "bookings", "coupons", ["coupon_id"], ["id"],
                          ondelete="SET NULL")
    op.create_check_constraint(op.f("ck_bookings_payment_plan_values"), "bookings",
                               "payment_plan IN ('full', 'standard', 'plus')")
    op.create_check_constraint(op.f("ck_bookings_cancel_source_values"), "bookings",
                               "cancel_source IS NULL OR cancel_source IN ('customer', 'company')")
    op.add_column("booking_legs", sa.Column("card_amount", MONEY, nullable=True))
    op.add_column("booking_legs", sa.Column("cash_amount", MONEY, nullable=True))
    op.add_column("cancellation_policies", sa.Column("plan", sa.String(10), nullable=True))
    op.create_check_constraint(op.f("ck_cancellation_policies_plan_values"), "cancellation_policies",
                               "plan IS NULL OR plan = 'plus'")

    op.execute("""
        WITH added AS (
            INSERT INTO cancellation_policies (name, valid_from, is_active, plan)
            SELECT 'Plus (24 saate kadar tam iade)', now(), true, 'plus'
            WHERE EXISTS (SELECT 1 FROM cancellation_policies)
            RETURNING id
        )
        INSERT INTO cancellation_policy_tiers (policy_id, hours_before_pickup, refund_percent)
        SELECT added.id, t.hours, t.percent FROM added, (VALUES (24, 100), (0, 0)) AS t(hours, percent)
    """)
    op.execute("""
        WITH closed AS (
            UPDATE commission_rules SET valid_to = now()
            WHERE scope = 'genel' AND is_active AND valid_from <= now()
              AND (valid_to IS NULL OR valid_to > now()) AND rate <> 0.25
            RETURNING id
        )
        INSERT INTO commission_rules (scope, scope_ref_id, rate, valid_from, valid_to, is_active)
        SELECT 'genel', NULL, 0.25, now(),
               (SELECT min(valid_from) FROM commission_rules WHERE scope = 'genel' AND is_active AND valid_from > now()),
               true
        WHERE EXISTS (SELECT 1 FROM closed)
    """)


def downgrade() -> None:
    # Komisyon sürümü geri alınmaz (K-02); Plus politikası kullanılmışsa rezervasyon ona bağlıdır, satır kalır. Etkin
    # kalırsa eski kod en yeni politika diye herkese uygular; bu yüzden kapatılır.
    op.execute("UPDATE cancellation_policies SET is_active = false WHERE plan = 'plus'")
    op.drop_constraint(op.f("ck_cancellation_policies_plan_values"), "cancellation_policies", type_="check")
    op.drop_column("cancellation_policies", "plan")
    op.drop_column("booking_legs", "cash_amount")
    op.drop_column("booking_legs", "card_amount")
    op.drop_constraint(op.f("ck_bookings_cancel_source_values"), "bookings", type_="check")
    op.drop_constraint(op.f("ck_bookings_payment_plan_values"), "bookings", type_="check")
    op.drop_constraint(op.f("fk_bookings_coupon_id_coupons"), "bookings", type_="foreignkey")
    for column in ("cancel_source", "coupon_id", "cash_amount", "card_amount", "discount_amount", "plan_fee",
                   "payment_plan"):
        op.drop_column("bookings", column)
    op.drop_table("coupons")
