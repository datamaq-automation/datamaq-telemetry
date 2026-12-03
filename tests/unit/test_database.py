"""tests/unit/test_database.py — Pruebas de la configuración de base de datos (database.py)."""

from sqlalchemy import create_engine

from src.infrastructure.sqlalchemy import database as database_mod
from src.infrastructure.sqlalchemy.database import (
    create_tables_if_needed,
    get_db_session,
    get_engine,
    get_session_factory,
    inicializar_base_en_lifespan,
)


def test_get_engine_cacheado():
    get_engine.cache_clear()

    engine = get_engine()

    assert engine is not None
    assert get_engine() is engine


def test_get_session_factory():
    get_engine.cache_clear()
    get_session_factory.cache_clear()

    factory = get_session_factory()

    assert factory is not None


def test_get_db_session():
    get_engine.cache_clear()
    get_session_factory.cache_clear()

    generador = get_db_session()
    db = next(generador)

    assert db is not None
    generador.close()


def test_create_tables_if_needed_success(monkeypatch):
    engine = create_engine("sqlite://")
    monkeypatch.setattr(database_mod, "get_engine", lambda: engine)

    create_tables_if_needed()


def test_create_tables_if_needed_error(monkeypatch):
    def _boom():
        raise RuntimeError("sin conexion")

    monkeypatch.setattr(database_mod, "get_lifespan_engine", _boom)

    logs_error = []
    monkeypatch.setattr(database_mod.logger, "exception", lambda msg, **kw: logs_error.append((msg, kw)))

    # En entorno no productivo no arroja excepción no capturada y registra a nivel error (#411)
    create_tables_if_needed()
    assert any(msg == "auto_create_tables_failed" for msg, _ in logs_error)


def test_inicializar_base_en_lifespan_test_exitoso():
    """El lifespan con APP_ENV=test se ejecuta limpiamente usando SQLite (#411)."""
    inicializar_base_en_lifespan()


def test_error_conexion_base_datos_lifespan_registra_error(monkeypatch):
    """Un error de conexión en el lifespan queda registrado con nivel de error (#411)."""
    from sqlalchemy.exc import OperationalError

    def _falla():
        raise OperationalError("SELECT 1", {}, Exception("Conexión rechazada"))

    monkeypatch.setattr(database_mod, "get_lifespan_engine", _falla)

    logs_error = []
    monkeypatch.setattr(database_mod.logger, "exception", lambda msg, **kw: logs_error.append((msg, kw)))

    inicializar_base_en_lifespan()

    assert any(msg in ("auto_create_tables_failed", "error_conexion_base_datos_lifespan") for msg, _ in logs_error)


def test_error_conexion_base_datos_lifespan_falla_en_produccion(monkeypatch):
    """En producción (APP_ENV=production), si la base no responde el lifespan falla el arranque (#411)."""
    import pytest
    from sqlalchemy.exc import OperationalError

    from src.infrastructure.settings.config import get_settings

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DEBUG", "false")
    monkeypatch.setenv("API_SECRET_KEY", "c" * 64)
    monkeypatch.setenv("OTP_HMAC_KEY", "d" * 64)
    monkeypatch.setenv("DB_PASSWORD", "password_fuerte_123")
    get_settings.cache_clear()

    def _falla():
        raise OperationalError("SELECT 1", {}, Exception("Conexión rechazada"))

    monkeypatch.setattr(database_mod, "get_lifespan_engine", _falla)

    with pytest.raises(OperationalError):
        inicializar_base_en_lifespan()

    get_settings.cache_clear()


def test_verificar_estado_migraciones_sincronizado(monkeypatch):
    from unittest.mock import MagicMock

    engine = create_engine("sqlite://")
    mock_context = MagicMock()
    mock_context.get_current_revision.return_value = "f6a7b8c9d0e1"
    mock_script = MagicMock()
    mock_script.get_current_head.return_value = "f6a7b8c9d0e1"

    monkeypatch.setattr(database_mod.MigrationContext, "configure", lambda conn: mock_context)
    monkeypatch.setattr(database_mod.ScriptDirectory, "from_config", lambda cfg: mock_script)

    resultado = database_mod.verificar_estado_migraciones(engine)
    assert resultado["sincronizado"] is True
    assert resultado["current_rev"] == "f6a7b8c9d0e1"
    assert resultado["head_rev"] == "f6a7b8c9d0e1"


def test_verificar_estado_migraciones_desfasaje(monkeypatch):
    from unittest.mock import MagicMock

    engine = create_engine("sqlite://")
    mock_context = MagicMock()
    mock_context.get_current_revision.return_value = "d4e5f6a7b8c9"
    mock_script = MagicMock()
    mock_script.get_current_head.return_value = "f6a7b8c9d0e1"

    monkeypatch.setattr(database_mod.MigrationContext, "configure", lambda conn: mock_context)
    monkeypatch.setattr(database_mod.ScriptDirectory, "from_config", lambda cfg: mock_script)

    resultado = database_mod.verificar_estado_migraciones(engine)
    assert resultado["sincronizado"] is False
    assert resultado["current_rev"] == "d4e5f6a7b8c9"
    assert resultado["head_rev"] == "f6a7b8c9d0e1"


def test_verificar_estado_migraciones_sin_alembic_ini(monkeypatch, tmp_path):
    from unittest.mock import MagicMock

    engine = create_engine("sqlite://")
    mock_context = MagicMock()
    mock_context.get_current_revision.return_value = "abc123"

    monkeypatch.setattr(database_mod.MigrationContext, "configure", lambda conn: mock_context)
    monkeypatch.setattr(database_mod.Path, "exists", lambda self: False)

    resultado = database_mod.verificar_estado_migraciones(engine)
    assert resultado["sincronizado"] is True
    assert resultado["detalle"] == "alembic_ini_no_encontrado"


def test_verificar_estado_migraciones_error_conexion(monkeypatch):
    def _boom():
        raise RuntimeError("db_down")

    monkeypatch.setattr(database_mod, "get_engine", _boom)

    resultado = database_mod.verificar_estado_migraciones()
    assert resultado["sincronizado"] is False
    assert "db_down" in resultado["error"]
