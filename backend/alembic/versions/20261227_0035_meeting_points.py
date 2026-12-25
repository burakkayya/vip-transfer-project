"""K-97: havalimanı buluşma noktası (koordinat, 12 dilde ad, sürücü notu, personel onayı).

Revision ID: 0035
Revises: 0034
"""

import sqlalchemy as sa
from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("meeting_guides", sa.Column("point_lat", sa.Numeric(9, 6), nullable=True))
    op.add_column("meeting_guides", sa.Column("point_lng", sa.Numeric(9, 6), nullable=True))
    op.add_column("meeting_guides", sa.Column("point_label", sa.JSON(), nullable=False, server_default="{}"))
    op.add_column("meeting_guides", sa.Column("driver_note", sa.String(300), nullable=False, server_default=""))
    op.add_column("meeting_guides", sa.Column("point_checked_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    for column in ("point_checked_at", "driver_note", "point_label", "point_lng", "point_lat"):
        op.drop_column("meeting_guides", column)
