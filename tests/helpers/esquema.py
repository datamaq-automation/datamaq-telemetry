"""tests/helpers/esquema.py — SQLite de test armado con `alembic upgrade head` (#387).

Se migra una plantilla una vez por proceso y cada test la copia, así el esquema es el de las migraciones.
La migración corre en un subproceso para no tocar el entorno ni el logging del test.
"""

import os
import sqlite3
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

from sqlalchemy import Engine

_RAIZ = Path(__file__).resolve().parents[2]


@lru_cache(maxsize=1)
def _plantilla() -> sqlite3.Connection:
    with tempfile.TemporaryDirectory() as carpeta:
        archivo = Path(carpeta) / "plantilla.db"
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=_RAIZ,
            env={**os.environ, "APP_ENV": "test", "DATABASE_URL": f"sqlite:///{archivo}"},
            check=True,
            capture_output=True,
        )
        origen = sqlite3.connect(archivo)
        memoria = sqlite3.connect(":memory:", check_same_thread=False)
        origen.backup(memoria)
        origen.close()
    # Los tests parten de tablas vacías: las filas semilla de las migraciones se quitan.
    tablas = memoria.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    for (tabla,) in tablas:
        if tabla != "alembic_version":
            memoria.execute(f'DELETE FROM "{tabla}"')
    memoria.commit()
    return memoria


def crear_esquema(engine: Engine) -> None:
    """Copia el esquema migrado en un engine SQLite vacío (reemplaza a `Base.metadata.create_all`)."""
    assert engine.dialect.name == "sqlite", "crear_esquema es solo para SQLite"
    conexion = engine.raw_connection()
    try:
        destino = conexion.driver_connection
        assert not destino.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone(), "la base ya tiene esquema"
        _plantilla().backup(destino)
    finally:
        conexion.close()
