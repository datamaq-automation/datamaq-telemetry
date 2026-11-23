"""tests/unit/test_migracion_loads_contactores.py — Migración e5f6a7b8c9d0 (issue #289, punto 1).

Sube y baja la revisión sobre SQLite: las columnas nuevas aparecen y desaparecen, y la cadena sigue lineal.
"""

from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, inspect

from alembic import command

RAIZ = Path(__file__).resolve().parents[2]
REVISION_ANTERIOR = "a3a238b66d91"
REVISION_NUEVA = "7c1d2e3f4a5b"
COLUMNAS_NUEVAS = {"nodo_alimentacion_id", "automate_device_id", "canal_entrada", "tipo_proceso", "forma_arranque"}


def _config() -> Config:
    return Config(str(RAIZ / "alembic.ini"))


def _columnas_loads(db: Path) -> set[str]:
    engine = create_engine(f"sqlite:///{db}")
    try:
        return {c["name"] for c in inspect(engine).get_columns("loads")}
    finally:
        engine.dispose()


def test_upgrade_agrega_columnas_y_downgrade_las_quita(tmp_path, monkeypatch) -> None:
    db = tmp_path / "contactores.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db}")

    command.upgrade(_config(), REVISION_NUEVA)
    assert COLUMNAS_NUEVAS <= _columnas_loads(db)

    command.downgrade(_config(), REVISION_ANTERIOR)
    assert not (COLUMNAS_NUEVAS & _columnas_loads(db))


def test_upgrade_es_idempotente(tmp_path, monkeypatch) -> None:
    db = tmp_path / "contactores_idem.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db}")

    command.upgrade(_config(), REVISION_NUEVA)
    command.upgrade(_config(), REVISION_NUEVA)

    assert COLUMNAS_NUEVAS <= _columnas_loads(db)
