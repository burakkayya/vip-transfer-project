"""DB-01: en az yetkili uygulama rolü.

Migration'lar tablo sahibi rolle (GETAWAY_DATABASE_URL, `migrate` hizmeti) çalışır. API ve işçi ayrı bir giriş
rolüyle bağlanır: tablo sahibi değildir, superuser değildir, şema değiştiremez (DDL yok, TRUNCATE yok, tetikleyici
kapatamaz). `audit_logs` ve `booking_activities` üzerinde UPDATE/DELETE yetkisi yoktur; saklama silmesi sahip rolüne ait
`retention_purge_protected` fonksiyonuyla yapılır (en kısa süreleri fonksiyon uygular). Bu işlev her migration'dan sonra çalışır, yeni tablolar varsayılan yetkilerle de kapsanır.

    python -m app.cli ensure-app-role   (GETAWAY_APP_DB_USER, GETAWAY_APP_DB_PASSWORD)
"""

from __future__ import annotations

import re

from sqlalchemy import text
from sqlalchemy.engine import Connection

_ROLE_RE = re.compile(r"^[a-z_][a-z0-9_]{2,62}$")
# Uygulamanın değiştirmemesi gereken tablolar (yalnızca okuma ve ekleme). Saklama silmesi sahip rolüne ait
# `retention_purge_protected` fonksiyonuyla (SECURITY DEFINER, migration 0024).
APPEND_ONLY = ("audit_logs", "booking_activities")


def ensure_app_role(conn: Connection, role: str, password: str) -> None:
    if not _ROLE_RE.match(role):
        raise ValueError("geçersiz rol adı")
    if len(password) < 24:
        raise ValueError("uygulama rolü parolası en az 24 karakter olmalı")
    owner = conn.execute(text("SELECT current_user")).scalar_one()
    exists = conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}).scalar()
    q = conn.exec_driver_sql
    # Parola bağlama parametresiyle verilemez (DDL); SQL dizesi olarak güvenli biçimde alıntılanır.
    quoted = "'" + password.replace("'", "''") + "'"
    if exists:
        q(f'ALTER ROLE "{role}" WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS '
          f"PASSWORD {quoted}")
    else:
        q(f'CREATE ROLE "{role}" WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS '
          f"PASSWORD {quoted}")
    q("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    q(f'GRANT USAGE ON SCHEMA public TO "{role}"')
    q(f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{role}"')
    q(f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO "{role}"')
    q(f'REVOKE TRUNCATE, REFERENCES, TRIGGER ON ALL TABLES IN SCHEMA public FROM "{role}"')
    for table in APPEND_ONLY:
        q(f'REVOKE UPDATE, DELETE ON {table} FROM "{role}"')
    if conn.execute(text("SELECT to_regprocedure('retention_purge_protected(timestamptz,timestamptz,timestamptz)')")).scalar():
        q(f'GRANT EXECUTE ON FUNCTION retention_purge_protected(timestamptz, timestamptz, timestamptz) TO "{role}"')
    if conn.execute(text("SELECT to_regprocedure('anonymize_customer_activity_locations(uuid)')")).scalar():
        q(f'GRANT EXECUTE ON FUNCTION anonymize_customer_activity_locations(uuid) TO "{role}"')
    q(f'ALTER DEFAULT PRIVILEGES FOR ROLE "{owner}" IN SCHEMA public '
      f'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO "{role}"')
    q(f'ALTER DEFAULT PRIVILEGES FOR ROLE "{owner}" IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO "{role}"')


def assert_not_superuser(conn: Connection) -> None:
    """Üretimde uygulama superuser ya da tablo sahibi rolle açılmaz (DB-01)."""
    row = conn.execute(text(
        "SELECT r.rolsuper, EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tableowner = current_user) "
        "FROM pg_roles r WHERE r.rolname = current_user")).one()
    if row[0] or row[1]:
        raise RuntimeError("üretimde uygulama superuser ya da tablo sahibi rolle bağlanamaz (DB-01): "
                           "GETAWAY_DATABASE_URL uygulama rolünü (getaway_app) kullanmalı")
