"""tests/unit/test_migracion_machines_automate.py — Migración f5a6b7c8d9e0 (#547): sube, baja y vuelve a subir."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

from alembic import command

RAIZ = Path(__file__).resolve().parents[2]
COLUMNAS = {"automate_device_id", "production_unit"}


def _config(url: str) -> Config:
    config = Config(str(RAIZ / "alembic.ini"))
    config.set_main_option("script_location", str(RAIZ / "alembic"))
    config.set_main_option("sqlalchemy.url", url)
    return config


def test_un_solo_head():
    assert len(ScriptDirectory.from_config(_config("sqlite://")).get_heads()) == 1


def test_upgrade_downgrade_upgrade_sobre_sqlite(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = _config(url)
    engine = create_engine(url)

    def columnas() -> set[str]:
        return {c["name"] for c in inspect(engine).get_columns("machines")}

    command.upgrade(config, "f5a6b7c8d9e0")
    assert COLUMNAS <= columnas()
    command.downgrade(config, "e4f5a6b7c8d9")
    assert not COLUMNAS & columnas()
    assert inspect(engine).get_unique_constraints("machines")  # el único del medidor sigue
    command.upgrade(config, "f5a6b7c8d9e0")
    assert COLUMNAS <= columnas()
