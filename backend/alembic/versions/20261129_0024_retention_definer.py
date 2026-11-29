"""Saklama silmesi sahip rolüne ait SECURITY DEFINER fonksiyona taşındı (DB-01/DB-02, K-83)

Önceden uygulama rolü `SET LOCAL getaway.retention_purge = 'on'` ile denetim kaydı ve yolculuk geçmişini
silebiliyordu (bayrağı her oturum açabilir). Artık uygulama rolünün bu iki tabloda UPDATE/DELETE yetkisi yoktur
(`app.db_roles`); süresi dolan kayıtlar yalnızca bu fonksiyonla silinir. Fonksiyon en kısa saklama sürelerini kendisi
uygular: uygulama ele geçirilse de yeni kayıtları silemez.

Revision ID: 0024
Revises: 0023
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0024"
down_revision: Union[str, None] = "0023"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION retention_purge_protected(
            activity_before timestamptz, location_before timestamptz, audit_before timestamptz)
        RETURNS TABLE (activities bigint, activity_locations bigint, audits bigint)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        BEGIN
            -- En kısa süreler (K-83: geçmiş ve denetim 2 yıl, konum 180 gün). Daha yeni kayıt silinmez.
            IF activity_before > now() - interval '365 days' OR audit_before > now() - interval '365 days'
               OR location_before > now() - interval '30 days' THEN
                RAISE EXCEPTION 'saklama sınırı en kısa süreden yeni olamaz';
            END IF;
            PERFORM set_config('getaway.retention_purge', 'on', true);
            DELETE FROM booking_activities WHERE occurred_at < activity_before;
            GET DIAGNOSTICS activities = ROW_COUNT;
            UPDATE booking_activities SET location = NULL
                WHERE location IS NOT NULL AND occurred_at < location_before;
            GET DIAGNOSTICS activity_locations = ROW_COUNT;
            DELETE FROM audit_logs WHERE created_at < audit_before;
            GET DIAGNOSTICS audits = ROW_COUNT;
            PERFORM set_config('getaway.retention_purge', 'off', true);
            RETURN NEXT;
        END;
        $$;
        """
    )
    op.execute("REVOKE ALL ON FUNCTION retention_purge_protected(timestamptz, timestamptz, timestamptz) FROM PUBLIC")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS retention_purge_protected(timestamptz, timestamptz, timestamptz)")
