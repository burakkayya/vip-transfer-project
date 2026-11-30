"""Personelin geçici parolası ilk girişte değiştirilmek zorunda (SEC-WEB-1)

Revision ID: 0026
Revises: 0025
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: Union[str, None] = "0025"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("must_change_password", sa.Boolean(), nullable=False,
                                     server_default=sa.false()))
    # Admin panelinden (actor_id dolu) açılıp hiç giriş yapmamış hesaplar da geçici paroladadır. CLI ile açılan
    # hesap (actor_id boş) parolayı kendisi seçtiği için işaretlenmez.
    op.execute("""
        UPDATE users SET must_change_password = true
        WHERE kind = 'staff' AND last_login_at IS NULL
          AND id::text IN (SELECT entity_id FROM audit_logs
                           WHERE action = 'staff_user.create' AND actor_id IS NOT NULL)
    """)


def downgrade() -> None:
    op.drop_column("users", "must_change_password")
