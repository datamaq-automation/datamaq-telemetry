"""tests/integration/conftest.py — Fixtures para tests de integración sin DDL artesanal (#387)."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from src.infrastructure.sqlalchemy.models import Base, DeviceModel
from tests.helpers.mysql import exigir_datamaq_ci, sin_mysql, url_mysql_test

_RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture()
def db_session() -> Iterator[Session]:
    """SQLite en memoria inicializada desde Base.metadata (sin DDL artesanal)."""
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)

    session_factory = sessionmaker(bind=engine)
    session = session_factory()
    session.add(DeviceModel(id="dev-001", device_uid="AA:BB:CC:DD:EE:FF", name="Test"))
    session.commit()

    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def mysql_session(monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    """Sesión contra MySQL real `datamaq_ci` inicializada con `alembic upgrade head` (#387, #399)."""
    db_url = url_mysql_test()
    if not db_url:
        sin_mysql("MYSQL_TEST_URL no configurada; omitiendo test contra MySQL datamaq_ci (#399).")
    exigir_datamaq_ci(db_url)

    try:
        engine = create_engine(db_url)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        sin_mysql("No fue posible conectar a MySQL datamaq_ci en este entorno (#399).")

    monkeypatch.setenv("DATABASE_URL", db_url)
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        engine.dispose()
