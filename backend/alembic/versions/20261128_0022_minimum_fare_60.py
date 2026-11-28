"""Asgari yolculuk (bacak) ücreti 30 € -> 60 €

Yalnızca varsayılan (30 €) değerinde kalan fiyat kuralları güncellenir; yöneticinin elle değiştirdiği
kurallara dokunulmaz. Verilmiş rezervasyonların fiyatı değişmez (fiyat rezervasyonda kilitlenir).

Revision ID: 0022
Revises: 0021
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0022"
down_revision: Union[str, None] = "0021"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("UPDATE pricing_rules SET minimum_price = 60 WHERE minimum_price = 30")


def downgrade() -> None:
    # Tek yönlü: hangi kuralların elle 60 € yapıldığı bilinemez; geri alma bilerek boş.
    pass
