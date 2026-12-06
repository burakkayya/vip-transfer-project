"""K-94 U-ETDS: son hatanın alındığı atama (sürücü, araç)

- uetds_submissions.error_driver_id / error_vehicle_id: bildirim hangi atamayla denenirken hata aldıysa o atama.
  Hata kaydının bacağı sonradan başka sürücüye ya da araca atanırsa görev bunu yeni bir istek sayar ve yeniden
  dener (kalıcı hatadan ya da sürücü kaldırılınca reddedilen iptalden sonra yeni atama bildirilmeden kalmasın);
  aynı atamayla alınan hata ise her dakika yinelenmez.

Revision ID: 0030
Revises: 0029
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: Union[str, None] = "0029"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("uetds_submissions", sa.Column("error_driver_id", sa.Uuid(), nullable=True))
    op.add_column("uetds_submissions", sa.Column("error_vehicle_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(op.f("fk_uetds_submissions_error_driver_id_drivers"), "uetds_submissions", "drivers",
                          ["error_driver_id"], ["id"])
    op.create_foreign_key(op.f("fk_uetds_submissions_error_vehicle_id_vehicles"), "uetds_submissions", "vehicles",
                          ["error_vehicle_id"], ["id"])


def downgrade() -> None:
    op.drop_constraint(op.f("fk_uetds_submissions_error_vehicle_id_vehicles"), "uetds_submissions",
                       type_="foreignkey")
    op.drop_constraint(op.f("fk_uetds_submissions_error_driver_id_drivers"), "uetds_submissions",
                       type_="foreignkey")
    op.drop_column("uetds_submissions", "error_vehicle_id")
    op.drop_column("uetds_submissions", "error_driver_id")
