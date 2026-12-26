"""K-102 müşteri haberleri

- outbound_messages.trip_update_id: uygulaması olan müşteriye giden push'un kaydı; uygulama onaylamazsa aynı içerik
  WhatsApp (olmazsa SMS) ile gider.
- booking_legs.refund_pickup_at: uçuşu iptal olduğu için alış saatini değiştiren müşterinin ilk alış saati; iptal
  kademesi bu saate göre kalır.
- uetds_submissions.stale: bildirimden sonra yolculuğun saati ya da adresi değişti.

Revision ID: 0032
Revises: 0031
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0032"
down_revision: Union[str, None] = "0031"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("outbound_messages", sa.Column("trip_update_id", sa.Uuid(), nullable=True))
    op.create_index(op.f("ix_outbound_messages_trip_update_id"), "outbound_messages", ["trip_update_id"])
    op.add_column("booking_legs", sa.Column("refund_pickup_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("uetds_submissions", sa.Column("stale", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column("uetds_submissions", "stale")
    op.drop_column("booking_legs", "refund_pickup_at")
    op.drop_index(op.f("ix_outbound_messages_trip_update_id"), table_name="outbound_messages")
    op.drop_column("outbound_messages", "trip_update_id")
