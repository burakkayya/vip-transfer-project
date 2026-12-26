"""K-106: geçici parolanın son geçerlilik anı (personel ve otel hesapları).

Revision ID: 0038
Revises: 0037
"""

import sqlalchemy as sa
from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("temp_password_expires_at", sa.DateTime(timezone=True), nullable=True))
    # Bekleyen geçici parolalar yayın anından itibaren 7 gün daha geçerlidir.
    op.execute("UPDATE users SET temp_password_expires_at = now() + interval '7 days' WHERE must_change_password")


def downgrade() -> None:
    op.drop_column("users", "temp_password_expires_at")
