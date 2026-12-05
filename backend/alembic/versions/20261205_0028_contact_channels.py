"""Müşteri iletişim kanalları (K-92): WhatsApp/SMS bildirim kaydı ve maskeli arama kaydı

- outbound_messages: uygulaması olmayan müşteriye giden WhatsApp/SMS iletisi, teslim durumu, SMS yedeği.
- call_sessions: Netgsm Netsantral çağrı bağlama istekleri (numara saklanmaz).

Revision ID: 0028
Revises: 0027
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: Union[str, None] = "0027"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "outbound_messages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("customer_id", sa.Uuid(), sa.ForeignKey("customers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("booking_leg_id", sa.Uuid(), sa.ForeignKey("booking_legs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("code", sa.String(50), nullable=False),
        sa.Column("channel", sa.String(10), nullable=False),
        sa.Column("template", sa.String(80), nullable=True),
        sa.Column("provider_message_id", sa.String(120), nullable=True),
        sa.Column("phone_index", sa.String(64), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("error", sa.String(255), nullable=True),
        sa.Column("sms_text", sa.Text(), nullable=True),
        sa.Column("payload", sa.Text(), nullable=True),
        sa.Column("sms_fallback_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_outbound_messages_customer_id", "outbound_messages", ["customer_id"])
    op.create_index("ix_outbound_messages_provider_message_id", "outbound_messages", ["provider_message_id"])
    op.create_index("ix_outbound_messages_phone_index", "outbound_messages", ["phone_index"])
    op.create_index("ix_outbound_messages_pending", "outbound_messages", ["channel", "status", "created_at"])

    op.create_table(
        "call_sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("booking_leg_id", sa.Uuid(), sa.ForeignKey("booking_legs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("initiator", sa.String(10), nullable=False),
        sa.Column("initiator_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("provider_ref", sa.String(120), nullable=True),
        sa.Column("error", sa.String(120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_call_sessions_leg_initiator", "call_sessions", ["booking_leg_id", "initiator", "created_at"])


def downgrade() -> None:
    op.drop_table("call_sessions")
    op.drop_table("outbound_messages")
