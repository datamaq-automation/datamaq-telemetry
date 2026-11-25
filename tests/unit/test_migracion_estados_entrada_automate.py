"""tests/unit/test_migracion_estados_entrada_automate.py — Migración 4f5a6b7c8d9e (issue #289, punto 2)."""

from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect

from alembic import command

RAIZ = Path(__file__).resolve().parents[2]
REVISION_ANTERIOR = "7c1d2e3f4a5b"
REVISION_NUEVA = "4f5a6b7c8d9e"
TABLA = "estados_entrada_automate"


def _config() -> Config:
    return Config(str(RAIZ / "alembic.ini"))


def test_upgrade_crea_la_tabla_y_downgrade_la_quita(tmp_path, monkeypatch) -> None:
    db = tmp_path / "estados.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db}")
    engine = create_engine(f"sqlite:///{db}")

    command.upgrade(_config(), REVISION_NUEVA)
    inspector = inspect(engine)
    assert TABLA in inspector.get_table_names()
    columnas = {c["name"] for c in inspector.get_columns(TABLA)}
    assert {"device_id", "canal", "valor", "t_utc", "fuente", "seq", "recibido_en", "desvio_reloj"} <= columnas

    command.downgrade(_config(), REVISION_ANTERIOR)
    assert TABLA not in inspect(engine).get_table_names()


def test_migracion_produccion_automate_crea_y_quita_la_tabla(tmp_path, monkeypatch) -> None:
    db = tmp_path / "produccion.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db}")
    engine = create_engine(f"sqlite:///{db}")
    cfg = _config()

    command.upgrade(cfg, "4b5c6d7e8f9a")
    assert "produccion_automate" in inspect(engine).get_table_names()

    command.downgrade(cfg, "3a4b5c6d7e8f")
    assert "produccion_automate" not in inspect(engine).get_table_names()
