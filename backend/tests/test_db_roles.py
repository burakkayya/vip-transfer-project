"""DB-01: uygulama rolü şema değiştiremez, denetim kaydını güncelleyemez; verilerle çalışabilir."""

import secrets

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ProgrammingError

from app.db import engine
from app.db_roles import assert_not_superuser, ensure_app_role

ROLE = "getaway_app_test"


@pytest.fixture
def app_engine(db_app):
    password = secrets.token_urlsafe(24)
    with engine.begin() as conn:
        ensure_app_role(conn, ROLE, password)
        ensure_app_role(conn, ROLE, password)  # tekrar çalıştırılabilir
    url = make_url(str(engine.url.render_as_string(hide_password=False))).set(username=ROLE, password=password)
    eng = create_engine(url)
    yield eng
    eng.dispose()
    # Test veritabanında kalıcı iz bırakmasın: rolün yetkileri, varsayılan yetkileri ve kendisi silinir.
    with engine.begin() as conn:
        conn.exec_driver_sql(f'DROP OWNED BY "{ROLE}"')
        conn.exec_driver_sql(f'DROP ROLE IF EXISTS "{ROLE}"')


def test_app_role_can_use_data_but_not_change_schema(app_engine):
    with app_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM regions")).scalar() >= 0
        assert_not_superuser(c)  # uygulama rolü üretim denetiminden geçer
        with pytest.raises(ProgrammingError):
            c.execute(text("CREATE TABLE x_should_fail (id int)"))
        c.rollback()
        with pytest.raises(ProgrammingError):
            c.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER ALL"))
        c.rollback()
        with pytest.raises(ProgrammingError):
            c.execute(text("UPDATE audit_logs SET action = action WHERE false"))
        c.rollback()
        with pytest.raises(ProgrammingError):
            c.execute(text("TRUNCATE trip_messages"))
        c.rollback()
        # Bayrak açılsa da uygulama rolü denetim kaydını ve geçmişi silemez (yetki yok).
        c.execute(text("SET LOCAL getaway.retention_purge = 'on'"))
        with pytest.raises(ProgrammingError):
            c.execute(text("DELETE FROM audit_logs WHERE false"))
        c.rollback()
        with pytest.raises(ProgrammingError):
            c.execute(text("DELETE FROM booking_activities WHERE false"))
        c.rollback()


def test_retention_runs_with_app_role_and_keeps_minimum_age(app_engine):
    """Saklama görevi uygulama rolüyle çalışır; eski denetim kaydını siler, yenisini silemez."""
    from datetime import datetime, timedelta, timezone

    from sqlalchemy.exc import InternalError
    from sqlalchemy.orm import Session

    from app import retention
    from app.models import AuditLog

    now = datetime.now(timezone.utc)
    with engine.begin() as conn:  # sahip rolle eski kayıt (ekleme serbest)
        conn.execute(text("INSERT INTO audit_logs (id, action, entity_type, created_at) "
                          "VALUES (gen_random_uuid(), 'test.old', 'x', :t)"), {"t": now - timedelta(days=retention.AUDIT_DAYS + 5)})
    with Session(app_engine) as db:
        assert retention.purge(db, now) >= 1
        db.commit()
    with Session(app_engine) as db:
        assert db.query(AuditLog).filter(AuditLog.action == "test.old").count() == 0
        # Fonksiyon en kısa süreyi kendisi uygular: "şimdi" sınırıyla her şeyi silme denemesi reddedilir.
        with pytest.raises((InternalError, ProgrammingError)):
            db.execute(text("SELECT * FROM retention_purge_protected(now(), now(), now())"))


def test_owner_connection_fails_production_check():
    with engine.connect() as c:
        with pytest.raises(RuntimeError):
            assert_not_superuser(c)


def test_weak_password_and_bad_role_rejected():
    with engine.begin() as conn:
        with pytest.raises(ValueError):
            ensure_app_role(conn, ROLE, "short")
        with pytest.raises(ValueError):
            ensure_app_role(conn, 'x"; drop', secrets.token_urlsafe(24))
