"""Hakediş için TCMB alış kuru ve nakit işte "yolcu gelmedi" kararı (K-88)

- exchange_rates.buying_rate: sürücü hakedişinin TL karşılığı bu kurla hesaplanır (müşteri fiyatı `rate`:
  TCMB efektif satış). Eski kayıtlarda boştur; hakediş bu durumda `rate` ile hesaplanır.
- booking_legs.cash_no_show_*: nakit işte yolcu gelmediğinde operasyonun kararı (sürücüye ödeme ya da ret).

Revision ID: 0027
Revises: 0026
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: Union[str, None] = "0026"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("exchange_rates", sa.Column("buying_rate", sa.Numeric(12, 4), nullable=True))
    op.add_column("booking_legs", sa.Column("cash_no_show_resolution", sa.String(10), nullable=True))
    op.add_column("booking_legs", sa.Column("cash_no_show_resolved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("booking_legs", sa.Column("cash_no_show_resolved_by", sa.Uuid(), sa.ForeignKey("users.id"),
                                            nullable=True))


def downgrade() -> None:
    op.drop_column("booking_legs", "cash_no_show_resolved_by")
    op.drop_column("booking_legs", "cash_no_show_resolved_at")
    op.drop_column("booking_legs", "cash_no_show_resolution")
    op.drop_column("exchange_rates", "buying_rate")
