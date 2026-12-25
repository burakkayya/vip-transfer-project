"""K-96: otel/villa partner paneli. Partner kaydı, partner kullanıcıları, rezervasyonda partner bilgisi.

Revision ID: 0037
Revises: 0036
"""

import sqlalchemy as sa
from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "partners",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("status", sa.String(10), server_default="aktif", nullable=False),
        sa.Column("markup_rate", sa.Numeric(4, 3), server_default="0.10", nullable=False),
        sa.Column("contact_phone", sa.Text(), nullable=False),
        sa.Column("contact_email", sa.Text(), nullable=False),
        sa.Column("billing_title", sa.String(200), nullable=True),
        sa.Column("tax_office", sa.String(100), nullable=True),
        sa.Column("tax_number", sa.Text(), nullable=True),
        sa.Column("billing_address", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("kind IN ('otel', 'villa')", name=op.f("ck_partners_kind_values")),
        sa.CheckConstraint("status IN ('aktif', 'pasif')", name=op.f("ck_partners_status_values")),
        sa.CheckConstraint("markup_rate >= 0 AND markup_rate <= 1", name=op.f("ck_partners_markup_range")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_partners")),
    )
    op.create_table(
        "partner_users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("partner_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(12), nullable=False),
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("role IN ('manager', 'reception')", name=op.f("ck_partner_users_role_values")),
        sa.ForeignKeyConstraint(["partner_id"], ["partners.id"], name=op.f("fk_partner_users_partner_id_partners")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_partner_users_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_partner_users")),
        sa.UniqueConstraint("user_id", name=op.f("uq_partner_users_user_id")),
    )
    op.create_index(op.f("ix_partner_users_partner_id"), "partner_users", ["partner_id"])
    op.add_column("bookings", sa.Column("partner_id", sa.Uuid(), nullable=True))
    op.add_column("bookings", sa.Column("partner_user_id", sa.Uuid(), nullable=True))
    op.add_column("bookings", sa.Column("partner_markup_rate", sa.Numeric(4, 3), nullable=True))
    op.add_column("bookings", sa.Column("partner_sale_amount", sa.Numeric(12, 2), nullable=True))
    op.create_foreign_key(op.f("fk_bookings_partner_id_partners"), "bookings", "partners", ["partner_id"], ["id"])
    op.create_foreign_key(op.f("fk_bookings_partner_user_id_partner_users"), "bookings", "partner_users",
                          ["partner_user_id"], ["id"])
    op.create_index(op.f("ix_bookings_partner_id"), "bookings", ["partner_id"])


def downgrade() -> None:
    # Eski kod 'partner' kaynağını ve kullanıcı türünü okuyamaz (bu kayıtları içeren listeler hata verir). Rezervasyon
    # admin girişi sayılır; hesap, denetim kaydı bağı bozulmadan kimliksiz ve kapalı bir kayda çevrilir.
    op.execute("UPDATE bookings SET source = 'admin' WHERE source = 'partner'")
    op.execute("DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE kind = 'partner')")
    op.execute("UPDATE users SET kind = 'customer', status = 'pasif', email = NULL, email_hash = NULL, "
               "password_hash = NULL WHERE kind = 'partner'")
    op.drop_index(op.f("ix_bookings_partner_id"), table_name="bookings")
    op.drop_constraint(op.f("fk_bookings_partner_user_id_partner_users"), "bookings", type_="foreignkey")
    op.drop_constraint(op.f("fk_bookings_partner_id_partners"), "bookings", type_="foreignkey")
    for column in ("partner_sale_amount", "partner_markup_rate", "partner_user_id", "partner_id"):
        op.drop_column("bookings", column)
    op.drop_table("partner_users")
    op.drop_table("partners")
