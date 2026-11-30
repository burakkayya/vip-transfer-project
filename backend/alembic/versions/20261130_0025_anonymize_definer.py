"""Silme talebinde yolculuk geçmişi konumu sahip fonksiyonuyla boşaltılır; saklama alt sınırı politikaya eşit
(SEC-DATA-1, SEC-DATA-9)

Uygulama rolünün `booking_activities` üzerinde UPDATE yetkisi yok (DB-01, migration 0024); müşteri anonimleştirmesi
konum boşaltmayı bu fonksiyonla yapar (yalnızca o müşterinin rezervasyonlarında, yalnızca `location` alanı).
`retention_purge_protected` en kısa süreleri saklama politikasına eşitler: geçmiş ve denetim 730 gün, konum 180 gün.

Revision ID: 0025
Revises: 0024
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0025"
down_revision: Union[str, None] = "0024"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_RETENTION_0024 = """
CREATE OR REPLACE FUNCTION retention_purge_protected(
    activity_before timestamptz, location_before timestamptz, audit_before timestamptz)
RETURNS TABLE (activities bigint, activity_locations bigint, audits bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF activity_before > now() - interval '365 days' OR audit_before > now() - interval '365 days'
       OR location_before > now() - interval '30 days' THEN
        RAISE EXCEPTION 'saklama sınırı en kısa süreden yeni olamaz';
    END IF;
    PERFORM set_config('getaway.retention_purge', 'on', true);
    DELETE FROM booking_activities WHERE occurred_at < activity_before;
    GET DIAGNOSTICS activities = ROW_COUNT;
    UPDATE booking_activities SET location = NULL WHERE location IS NOT NULL AND occurred_at < location_before;
    GET DIAGNOSTICS activity_locations = ROW_COUNT;
    DELETE FROM audit_logs WHERE created_at < audit_before;
    GET DIAGNOSTICS audits = ROW_COUNT;
    PERFORM set_config('getaway.retention_purge', 'off', true);
    RETURN NEXT;
END;
$$;
"""


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION anonymize_customer_activity_locations(p_customer uuid)
        RETURNS bigint
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        DECLARE n bigint;
        BEGIN
            PERFORM set_config('getaway.retention_purge', 'on', true);
            UPDATE booking_activities SET location = NULL
                WHERE location IS NOT NULL
                  AND booking_id IN (SELECT id FROM bookings WHERE customer_id = p_customer);
            GET DIAGNOSTICS n = ROW_COUNT;
            PERFORM set_config('getaway.retention_purge', 'off', true);
            RETURN n;
        END;
        $$;
        """
    )
    op.execute("REVOKE ALL ON FUNCTION anonymize_customer_activity_locations(uuid) FROM PUBLIC")
    op.execute(
        """
        CREATE OR REPLACE FUNCTION retention_purge_protected(
            activity_before timestamptz, location_before timestamptz, audit_before timestamptz)
        RETURNS TABLE (activities bigint, activity_locations bigint, audits bigint)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
        BEGIN
            -- Saklama politikasının süreleri (K-83): geçmiş ve denetim 730 gün, konum 180 gün (uygulama ve veritabanı
            -- saati arasındaki farka 1 gün pay). Daha yeni kayıt silinmez.
            IF activity_before > now() - interval '729 days' OR audit_before > now() - interval '729 days'
               OR location_before > now() - interval '179 days' THEN
                RAISE EXCEPTION 'saklama sınırı politika süresinden yeni olamaz';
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


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS anonymize_customer_activity_locations(uuid)")
    # 0024'teki alt sınırlar (365/30 gün) geri gelir.
    op.execute(_RETENTION_0024)
