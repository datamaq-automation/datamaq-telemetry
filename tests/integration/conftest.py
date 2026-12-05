"""tests/integration/conftest.py — Fixtures para tests de integración sin DDL artesanal (#387)."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from src.infrastructure.sqlalchemy.models import DeviceModel
from tests.helpers.esquema import crear_esquema
from tests.helpers.mysql import exigir_datamaq_ci, sin_mysql, solo_conectar_a, url_mysql_test, vaciar_datamaq_ci

_RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture()
def db_session() -> Iterator[Session]:
    """SQLite en memoria armada con las migraciones (#387)."""
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    crear_esquema(engine)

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
def mysql_url(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """URL de `datamaq_ci` con la base vacía y reservada para este test (#387, #399)."""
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
    # Una sola base para todos: el candado serializa los workers de xdist y los runs simultáneos.
    # solo_conectar_a: si algo (alembic, settings) intentara otra base, el test falla sin llegar a conectarse.
    with solo_conectar_a(db_url), engine.connect() as candado:
        assert candado.execute(text("SELECT GET_LOCK('datamaq_ci_tests', 300)")).scalar() == 1
        try:
            vaciar_datamaq_ci(engine)
            yield db_url
        finally:
            candado.execute(text("SELECT RELEASE_LOCK('datamaq_ci_tests')"))
            engine.dispose()


@pytest.fixture()
def alembic_mysql(mysql_url: str) -> Config:
    cfg = Config(str(_RAIZ / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", mysql_url)
    return cfg


@pytest.fixture()
def mysql_session(mysql_url: str, alembic_mysql: Config) -> Iterator[Session]:
    """Sesión contra MySQL real `datamaq_ci` inicializada con `alembic upgrade head` (#387, #399)."""
    command.upgrade(alembic_mysql, "head")
    engine = create_engine(mysql_url)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        engine.dispose()
