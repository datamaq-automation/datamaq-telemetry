"""tests/integration/conftest.py — Fixtures para tests de integración sin DDL artesanal (#387)."""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from src.infrastructure.sqlalchemy.models import Base, DeviceModel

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
    db_url = os.getenv("MYSQL_TEST_URL") or os.getenv("DATABASE_URL_TEST")
    if not db_url:
        pytest.skip("MYSQL_TEST_URL no configurada; omitiendo test contra MySQL datamaq_ci (#399).")
    url_obj = make_url(db_url)
    assert url_obj.database == "datamaq_ci", f"Seguridad: base debe ser 'datamaq_ci', no '{url_obj.database}'"

    try:
        engine = create_engine(db_url)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        pytest.skip("No fue posible conectar a MySQL datamaq_ci en este entorno (#399).")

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
